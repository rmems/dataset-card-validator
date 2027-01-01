"""Declaration and observed-schema types, normalization, inference, and diffing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .errors import InventoryError, SchemaError

SCALAR_DTYPES = frozenset({"string", "bool", "int32", "int64", "float32", "float64", "json"})

_DECLARED_KIND = {
    "string": "string",
    "bool": "bool",
    "int32": "int",
    "int64": "int",
    "float32": "float",
    "float64": "float",
    "json": "json",
}

_KNOWN_KINDS = frozenset(
    {"string", "bool", "int", "float", "struct", "list", "json", "null", "unknown"}
)

PART_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)((?:\[\])*)$")
_ATOM_RE = re.compile(r"[a-z][a-z0-9_]*")


@dataclass
class TypeNode:
    """A schema node: scalar kind(s), struct children, or list element type."""

    kinds: set[str] = field(default_factory=set)
    children: dict[str, TypeNode] = field(default_factory=dict)
    elem: TypeNode | None = None


def clone_node(node: TypeNode) -> TypeNode:
    out = TypeNode(kinds=set(node.kinds))
    out.children = {name: clone_node(child) for name, child in node.children.items()}
    if node.elem is not None:
        out.elem = clone_node(node.elem)
    return out


def merge_nodes(left: TypeNode, right: TypeNode) -> TypeNode:
    """Return the union of two observed schema nodes."""

    out = TypeNode(kinds=set(left.kinds) | set(right.kinds))
    for name in sorted(set(left.children) | set(right.children)):
        if name in left.children and name in right.children:
            out.children[name] = merge_nodes(left.children[name], right.children[name])
        elif name in left.children:
            out.children[name] = clone_node(left.children[name])
        else:
            out.children[name] = clone_node(right.children[name])
    if left.elem is not None and right.elem is not None:
        out.elem = merge_nodes(left.elem, right.elem)
    elif left.elem is not None:
        out.elem = clone_node(left.elem)
    elif right.elem is not None:
        out.elem = clone_node(right.elem)
    return out


def _merge_into(target: TypeNode, source: TypeNode) -> None:
    target.kinds |= source.kinds
    for name, child in source.children.items():
        if name in target.children:
            _merge_into(target.children[name], child)
        else:
            target.children[name] = clone_node(child)
    if source.elem is not None:
        if target.elem is None:
            target.elem = clone_node(source.elem)
        else:
            _merge_into(target.elem, source.elem)


def _feature_node(feature: Any) -> TypeNode:
    if not isinstance(feature, dict):
        raise SchemaError("feature must be an object")
    name = feature.get("name")
    if not isinstance(name, str) or not name:
        raise SchemaError(f"feature name must be a non-empty string: {name!r}")
    kinds = [key for key in ("dtype", "struct", "list") if key in feature]
    if len(kinds) != 1:
        got = ", ".join(kinds) if kinds else "none"
        raise SchemaError(f"feature {name!r} needs exactly one of dtype/struct/list, got {got}")
    kind = kinds[0]
    if kind == "dtype":
        dtype = feature["dtype"]
        if not isinstance(dtype, str) or dtype not in SCALAR_DTYPES:
            raise SchemaError(f"unsupported dtype on {name!r}: {dtype!r}")
        return TypeNode(kinds={_DECLARED_KIND[dtype]})
    if kind == "struct":
        children = feature["struct"]
        if not isinstance(children, list) or not children:
            raise SchemaError(f"struct on {name!r} must be a non-empty list of features")
        node = TypeNode(kinds={"struct"})
        for child in children:
            child_node = _feature_node(child)
            child_name = child["name"]
            if child_name in node.children:
                raise SchemaError(f"duplicate feature name {child_name!r} under {name!r}")
            node.children[child_name] = child_node
        return node
    item = feature["list"]
    node = TypeNode(kinds={"list"})
    if isinstance(item, str):
        if item not in SCALAR_DTYPES:
            raise SchemaError(f"unsupported list dtype on {name!r}: {item!r}")
        node.elem = TypeNode(kinds={_DECLARED_KIND[item]})
        return node
    if not isinstance(item, list) or not item:
        raise SchemaError(
            f"list on {name!r} must be a dtype string or a non-empty list of features"
        )
    elem = TypeNode(kinds={"struct"})
    for child in item:
        child_node = _feature_node(child)
        child_name = child["name"]
        if child_name in elem.children:
            raise SchemaError(f"duplicate feature name {child_name!r} under {name!r}[]")
        elem.children[child_name] = child_node
    node.elem = elem
    return node


def declaration_schema(features: list[dict]) -> TypeNode:
    """Build the root struct node for a list of validated features."""

    root = TypeNode(kinds={"struct"})
    for feature in features:
        node = _feature_node(feature)
        name = feature["name"]
        if name in root.children:
            raise SchemaError(f"duplicate feature name {name!r} under <top level>")
        root.children[name] = node
    return root


def infer_value(value: Any) -> TypeNode:
    """Infer an observed schema node from one JSON value."""

    if value is None:
        return TypeNode(kinds={"null"})
    if isinstance(value, bool):
        return TypeNode(kinds={"bool"})
    if isinstance(value, int):
        return TypeNode(kinds={"int"})
    if isinstance(value, float):
        return TypeNode(kinds={"float"})
    if isinstance(value, str):
        return TypeNode(kinds={"string"})
    if isinstance(value, dict):
        node = TypeNode(kinds={"struct"})
        for key in sorted(value):
            node.children[key] = infer_value(value[key])
        return node
    if isinstance(value, list):
        node = TypeNode(kinds={"list"})
        if value:
            elem = infer_value(value[0])
            for item in value[1:]:
                elem = merge_nodes(elem, infer_value(item))
            node.elem = elem
        return node
    raise InventoryError(f"unsupported JSON value type in release file: {type(value).__name__}")


def infer_records(records: list[Any]) -> TypeNode:
    """Merge record-shaped JSON objects into one observed root struct node."""

    root = TypeNode(kinds={"struct"})
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            raise InventoryError(
                f"release record {index} must be a JSON object, got {type(record).__name__}"
            )
        root = merge_nodes(root, infer_value(record))
    return root


def format_type(node: TypeNode) -> str:
    """Format a node as a stable type expression, e.g. `list<struct> | string`."""

    kinds = set(node.kinds)
    if len(kinds) > 1:
        kinds.discard("null")
    if not kinds:
        return "null"
    parts: list[str] = []
    for kind in sorted(kinds):
        if kind == "list":
            inner = format_type(node.elem) if node.elem is not None else "unknown"
            parts.append(f"list<{inner}>")
        else:
            parts.append(kind)
    return " | ".join(parts)


def flatten_nodes(node: TypeNode, path: str = "") -> dict[str, str]:
    """Flatten a schema tree into path -> type expression entries."""

    out: dict[str, str] = {}
    if path:
        out[path] = format_type(node)
    if node.elem is not None and path:
        out.update(flatten_nodes(node.elem, path + "[]"))
    for name in sorted(node.children):
        child_path = name if not path else f"{path}.{name}"
        out.update(flatten_nodes(node.children[name], child_path))
    return out


class _TypeParser:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def skip_ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos].isspace():
            self.pos += 1

    def parse_union(self) -> TypeNode:
        nodes = [self.parse_atom()]
        while True:
            self.skip_ws()
            if self.pos < len(self.text) and self.text[self.pos] == "|":
                self.pos += 1
                nodes.append(self.parse_atom())
            else:
                break
        out = TypeNode()
        for node in nodes:
            _merge_into(out, node)
        return out

    def parse_atom(self) -> TypeNode:
        self.skip_ws()
        match = _ATOM_RE.match(self.text, self.pos)
        if match is None:
            raise SchemaError(f"invalid type expression: {self.text!r}")
        name = match.group(0)
        self.pos = match.end()
        if name == "list":
            self.skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != "<":
                raise SchemaError(f"list type needs an element type: {self.text!r}")
            self.pos += 1
            elem = self.parse_union()
            self.skip_ws()
            if self.pos >= len(self.text) or self.text[self.pos] != ">":
                raise SchemaError(f"unterminated list type: {self.text!r}")
            self.pos += 1
            return TypeNode(kinds={"list"}, elem=elem)
        if name not in _KNOWN_KINDS:
            raise SchemaError(f"unknown type {name!r} in {self.text!r}")
        return TypeNode(kinds={name})


def parse_type(text: str) -> TypeNode:
    if not isinstance(text, str) or text.strip() == "":
        raise SchemaError(f"type expression must be a non-empty string: {text!r}")
    parser = _TypeParser(text)
    node = parser.parse_union()
    parser.skip_ws()
    if parser.pos != len(text):
        raise SchemaError(f"invalid type expression: {text!r}")
    return node


def _navigate_for_path(root: TypeNode, path: str) -> TypeNode:
    node = root
    if path == "":
        return node
    for raw_part in path.split("."):
        match = PART_RE.fullmatch(raw_part)
        if match is None:
            raise SchemaError(f"invalid field path: {path!r}")
        name = match.group(1)
        brackets = len(match.group(2)) // 2
        child = node.children.get(name)
        if child is None:
            child = TypeNode()
            node.children[name] = child
        node = child
        for _ in range(brackets):
            if node.elem is None:
                node.elem = TypeNode()
            node = node.elem
    return node


def unflatten_nodes(fields: dict[str, str]) -> TypeNode:
    """Rebuild a schema tree from path -> type expression entries."""

    if not isinstance(fields, dict):
        raise SchemaError("fields must be an object mapping field paths to types")
    root = TypeNode(kinds={"struct"})
    for path in sorted(fields):
        if not isinstance(path, str) or path == "":
            raise SchemaError(f"field path must be a non-empty string: {path!r}")
        node = _navigate_for_path(root, path)
        _merge_into(node, parse_type(fields[path]))
    _validate_complete(root, "")
    return root


def _validate_complete(node: TypeNode, path: str) -> None:
    where = path or "<root>"
    if not node.kinds:
        raise SchemaError(f"missing type for field path {where!r}")
    if node.children and "struct" not in node.kinds:
        raise SchemaError(f"field path {where!r} has nested fields but is not a struct")
    if node.elem is not None:
        if "list" not in node.kinds:
            raise SchemaError(f"field path {where!r} has list elements but is not a list")
        _validate_complete(node.elem, path + "[]" if path else "[]")
    for name in sorted(node.children):
        child_path = name if not path else f"{path}.{name}"
        _validate_complete(node.children[name], child_path)


def _scalar_accepts(declared_kind: str) -> set[str]:
    if declared_kind == "float":
        return {"float", "int"}
    return {declared_kind}


def _elem_compatible(declared_elem: TypeNode | None, observed_elem: TypeNode | None) -> bool:
    if declared_elem is None or observed_elem is None:
        return True
    if len(declared_elem.kinds) != 1:
        return True
    decl_kind = next(iter(declared_elem.kinds))
    obs_kinds = set(observed_elem.kinds) - {"null"}
    if "unknown" in obs_kinds:
        obs_kinds.discard("unknown")
    if not obs_kinds:
        return True
    if decl_kind == "json":
        return True
    if decl_kind == "struct":
        return obs_kinds == {"struct"}
    if decl_kind == "list":
        if obs_kinds != {"list"}:
            return False
        return _elem_compatible(declared_elem.elem, observed_elem.elem)
    return obs_kinds <= _scalar_accepts(decl_kind)


def is_compatible(declared: TypeNode, observed: TypeNode) -> bool:
    """Return whether an observed type is accepted by a declared type."""

    if len(declared.kinds) != 1:
        raise SchemaError("declared schema node must have exactly one kind")
    decl_kind = next(iter(declared.kinds))
    obs_kinds = set(observed.kinds) - {"null"}
    if "unknown" in obs_kinds:
        obs_kinds.discard("unknown")
    if not obs_kinds:
        return True
    if decl_kind == "json":
        return True
    if decl_kind == "list":
        if obs_kinds - {"list"}:
            return False
        return _elem_compatible(declared.elem, observed.elem)
    if decl_kind == "struct":
        return obs_kinds == {"struct"}
    return obs_kinds <= _scalar_accepts(decl_kind)


def child_path(parent_path: str, name: str) -> str:
    return f"{parent_path}.{name}" if parent_path else name


def nodes_by_path(node: TypeNode, path: str = "") -> dict[str, TypeNode]:
    """Return every node in a tree keyed by its dotted field path."""

    out: dict[str, TypeNode] = {}
    if path:
        out[path] = node
    for name in sorted(node.children):
        out.update(nodes_by_path(node.children[name], child_path(path, name)))
    if node.elem is not None and path:
        out.update(nodes_by_path(node.elem, path + "[]"))
    return out


def _finding(code: str, scope: str, path: str, message: str, **extra: Any) -> dict:
    item: dict = {"code": code, "scope": scope, "path": path, "message": message}
    for key, value in extra.items():
        if value is not None:
            item[key] = value
    return item


def _diff_children(
    declared_children: dict[str, TypeNode],
    observed_children: dict[str, TypeNode],
    parent_path: str,
    scope: str,
    findings: list[dict],
    readme_label: str,
    per_file_nodes: dict[str, dict[str, TypeNode]] | None,
) -> None:
    for name in sorted(declared_children):
        path = child_path(parent_path, name)
        declared = declared_children[name]
        if name not in observed_children:
            if scope == "card":
                findings.append(
                    _finding(
                        "field_added",
                        scope,
                        path,
                        f"field `{path}` ({format_type(declared)}) is declared but missing from {readme_label}",
                    )
                )
            else:
                findings.append(
                    _finding(
                        "field_missing",
                        scope,
                        path,
                        f"declared field `{path}` ({format_type(declared)}) does not appear in any release file",
                    )
                )
            continue
        _diff_node(
            declared,
            observed_children[name],
            path,
            scope,
            findings,
            readme_label,
            per_file_nodes,
        )
    for name in sorted(set(observed_children) - set(declared_children)):
        path = child_path(parent_path, name)
        observed = observed_children[name]
        if scope == "card":
            findings.append(
                _finding(
                    "field_missing",
                    scope,
                    path,
                    f"field `{path}` ({format_type(observed)}) is present in {readme_label} but missing from the declaration",
                )
            )
        else:
            findings.append(
                _finding(
                    "field_added",
                    scope,
                    path,
                    f"field `{path}` ({format_type(observed)}) appears in release files but is not declared",
                )
            )


def _diff_node(
    declared: TypeNode,
    observed: TypeNode,
    path: str,
    scope: str,
    findings: list[dict],
    readme_label: str,
    per_file_nodes: dict[str, dict[str, TypeNode]] | None,
) -> None:
    if not is_compatible(declared, observed):
        expected = format_type(declared)
        actual = format_type(observed)
        files: dict[str, str] | None = None
        if scope == "release" and per_file_nodes:
            files = {}
            for file_path in sorted(per_file_nodes):
                node = per_file_nodes[file_path].get(path)
                if node is not None and not is_compatible(declared, node):
                    files[file_path] = format_type(node)
        if scope == "card":
            message = (
                f"field `{path}` is {expected} in the declaration but {actual} in {readme_label}"
            )
        else:
            detail = ""
            if files:
                detail = (
                    " ("
                    + ", ".join(
                        f"{file_path}: {file_type}"
                        for file_path, file_type in sorted(files.items())
                    )
                    + ")"
                )
            message = f"field `{path}` is declared {expected} but observed {actual} in release files{detail}"
        findings.append(
            _finding(
                "field_type_changed",
                scope,
                path,
                message,
                expected=expected,
                actual=actual,
                files=files,
            )
        )
        return
    if len(declared.kinds) != 1:
        return
    declared_kind = next(iter(declared.kinds))
    if declared_kind == "json":
        return
    if declared_kind == "struct":
        if observed.kinds - {"null", "unknown"}:
            _diff_children(
                declared.children,
                observed.children,
                path,
                scope,
                findings,
                readme_label,
                per_file_nodes,
            )
        return
    if (
        declared_kind == "list"
        and declared.elem is not None
        and "struct" in declared.elem.kinds
        and observed.elem is not None
        and "struct" in observed.elem.kinds
        and (observed.elem.kinds - {"null", "unknown"})
    ):
        _diff_children(
            declared.elem.children,
            observed.elem.children,
            path + "[]",
            scope,
            findings,
            readme_label,
            per_file_nodes,
        )


def diff_schemas(
    declared_root: TypeNode,
    observed_root: TypeNode,
    *,
    scope: str,
    readme_label: str = "README.md",
    per_file_nodes: dict[str, dict[str, TypeNode]] | None = None,
) -> list[dict]:
    """Report field additions, removals and type changes between two schema trees."""

    findings: list[dict] = []
    _diff_children(
        declared_root.children,
        observed_root.children,
        "",
        scope,
        findings,
        readme_label,
        per_file_nodes,
    )
    return findings
