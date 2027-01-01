"""Factory-compatible declaration validation, YAML metadata and Markdown rendering."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

from .errors import DeclarationError
from .schema import SCALAR_DTYPES

DATASET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DEFAULT_CONFIG_NAME = "default"
DEFAULT_SPLIT = "train"
DEFAULT_DATA_FILES = ("data/raw/batch-*.jsonl",)

FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
DATA_FILE_RE = re.compile(r"^data/raw/[A-Za-z0-9_*?./-]+$")

TOP_LEVEL_KEYS = frozenset(
    {
        "version",
        "dataset",
        "issues",
        "note",
        "config_name",
        "split",
        "data_files",
        "features",
        "disclosures",
    }
)
FEATURE_KEYS = frozenset({"name", "dtype", "struct", "list", "optional", "note"})
DISCLOSURE_KEYS = frozenset({"summary", "ids", "issues"})

ISSUE_URL = "https://github.com/rmems/synthetic-factory/issues"

PLAIN_SCALAR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
YAML_RESERVED = frozenset(
    {"true", "false", "null", "yes", "no", "on", "off", "y", "n", "~", "none"}
)


def _require(condition: object, message: str) -> None:
    if not condition:
        raise DeclarationError(message)


def load_declaration(path: str | Path) -> dict:
    """Load and validate one declaration JSON file named <dataset>.json."""

    declaration_path = Path(path)
    dataset = declaration_path.stem
    _require(
        DATASET_NAME_RE.fullmatch(dataset) is not None,
        f"invalid declaration filename (expected <dataset>.json): {declaration_path.name!r}",
    )
    try:
        raw = json.loads(declaration_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DeclarationError(f"cannot read declaration {declaration_path}: {exc}") from exc
    return validate_declaration(raw, dataset)


def validate_declaration(payload: object, dataset: str) -> dict:
    """Validate one parsed declaration payload and return it normalized."""

    _require(isinstance(payload, dict), "declaration must be a JSON object")
    payload = cast(dict, payload)
    note = _validate_identity(payload, dataset)
    config_name, split = _validate_config_and_split(payload)
    data_files = _validate_data_files(payload.get("data_files", list(DEFAULT_DATA_FILES)))

    raw_features = payload.get("features", [])
    _require(isinstance(raw_features, list), "features must be a list")
    features = [_validate_feature(node, ()) for node in raw_features]
    _reject_duplicate_names(features, ())

    raw_disclosures = payload.get("disclosures", [])
    _require(isinstance(raw_disclosures, list), "disclosures must be a list")
    disclosures = [_validate_disclosure(item) for item in raw_disclosures]

    issues = _validate_issues(payload.get("issues", []), "issues")

    return {
        "version": 1,
        "dataset": dataset,
        "issues": issues,
        "note": note,
        "config_name": config_name,
        "split": split,
        "data_files": data_files,
        "features": features,
        "disclosures": disclosures,
    }


def _validate_identity(payload: dict, dataset: str) -> str:
    unknown = sorted(set(payload) - TOP_LEVEL_KEYS)
    _require(not unknown, f"unknown declaration key(s): {', '.join(unknown)}")
    _require(payload.get("version") == 1, "declaration version must be 1")
    _require(
        payload.get("dataset") == dataset,
        f"declaration dataset {payload.get('dataset')!r} does not match {dataset!r}",
    )
    note = payload.get("note")
    _require(
        isinstance(note, str) and note.strip() != "",
        "declaration needs a non-empty 'note' explaining the hand-declared schema",
    )
    return cast(str, note).strip()


def _validate_config_and_split(payload: dict) -> tuple[str, str]:
    config_name = payload.get("config_name", DEFAULT_CONFIG_NAME)
    _require(
        isinstance(config_name, str) and DATASET_NAME_RE.fullmatch(config_name),
        f"invalid config_name: {config_name!r}",
    )
    split = payload.get("split", DEFAULT_SPLIT)
    _require(
        isinstance(split, str) and DATASET_NAME_RE.fullmatch(split),
        f"invalid split: {split!r}",
    )
    return cast(str, config_name), cast(str, split)


def _validate_data_files(raw_data_files: object) -> list[str]:
    if isinstance(raw_data_files, str):
        raw_data_files = [raw_data_files]
    _require(
        isinstance(raw_data_files, list) and raw_data_files,
        "data_files must be a non-empty string or list of strings",
    )
    data_files: list[str] = []
    for pattern in cast(list, raw_data_files):
        _require(
            isinstance(pattern, str) and DATA_FILE_RE.fullmatch(pattern) is not None,
            f"data_files pattern must be a repo-relative data/raw/ path: {pattern!r}",
        )
        _require(".." not in pattern, f"data_files pattern escapes the repo: {pattern!r}")
        _require(
            all("**" not in segment or segment == "**" for segment in pattern.split("/")),
            f"recursive wildcard '**' must occupy an entire path segment: {pattern!r}",
        )
        _require(pattern not in data_files, f"duplicate data_files pattern: {pattern!r}")
        data_files.append(pattern)
    return data_files


def _validate_issues(value: object, label: str) -> list[int]:
    _require(isinstance(value, list), f"{label} must be a list of issue numbers")
    issues: list[int] = []
    for number in cast(list, value):
        _require(
            isinstance(number, int) and not isinstance(number, bool) and number > 0,
            f"{label} entries must be positive integers: {number!r}",
        )
        issues.append(number)
    return issues


def _validate_feature(node: object, path: tuple[str, ...]) -> dict:
    where = ".".join(path) or "<top level>"
    _require(isinstance(node, dict), f"feature under {where} must be an object")
    node = cast(dict, node)
    unknown = sorted(set(node) - FEATURE_KEYS)
    _require(not unknown, f"unknown feature key(s) under {where}: {', '.join(unknown)}")
    name = node.get("name")
    _require(
        isinstance(name, str) and FIELD_NAME_RE.fullmatch(name) is not None,
        f"invalid feature name under {where}: {name!r}",
    )
    name = cast(str, name)
    here = (*path, name)

    kind = _single_feature_kind(node, here)
    out = _feature_value(node, kind, here)
    _apply_feature_annotations(node, out, here)
    return out


def _single_feature_kind(node: dict, here: tuple[str, ...]) -> str:
    kinds = [key for key in ("dtype", "struct", "list") if key in node]
    _require(
        len(kinds) == 1,
        f"feature {'.'.join(here)} needs exactly one of dtype/struct/list, got {kinds or ['none']}",
    )
    return kinds[0]


def _feature_value(node: dict, kind: str, here: tuple[str, ...]) -> dict:
    out: dict = {"name": here[-1]}
    if kind == "dtype":
        out["dtype"] = _feature_dtype(node["dtype"], here)
    elif kind == "struct":
        out["struct"] = _feature_struct(node["struct"], here)
    else:
        out["list"] = _feature_list(node["list"], here)
    return out


def _feature_dtype(dtype: Any, here: tuple[str, ...]) -> str:
    _require(
        isinstance(dtype, str) and dtype in SCALAR_DTYPES,
        f"unsupported dtype on {'.'.join(here)}: {dtype!r} "
        f"(allowed: {', '.join(sorted(SCALAR_DTYPES))})",
    )
    return cast(str, dtype)


def _feature_struct(children: object, here: tuple[str, ...]) -> list[dict]:
    _require(
        isinstance(children, list) and children,
        f"struct on {'.'.join(here)} must be a non-empty list of features",
    )
    struct = [_validate_feature(child, here) for child in cast(list, children)]
    _reject_duplicate_names(struct, here)
    return struct


def _feature_list(children: object, here: tuple[str, ...]) -> object:
    if isinstance(children, str):
        _require(
            children in SCALAR_DTYPES,
            f"unsupported list dtype on {'.'.join(here)}: {children!r}",
        )
        return children
    _require(
        isinstance(children, list) and children,
        f"list on {'.'.join(here)} must be a dtype string or a non-empty list of features",
    )
    items = [_validate_feature(child, (*here, "[]")) for child in cast(list, children)]
    _reject_duplicate_names(items, (*here, "[]"))
    return items


def _apply_feature_annotations(node: dict, out: dict, here: tuple[str, ...]) -> None:
    if "optional" in node:
        _require(
            isinstance(node["optional"], bool),
            f"optional on {'.'.join(here)} must be a boolean",
        )
        out["optional"] = node["optional"]
    if "note" in node:
        _require(
            isinstance(node["note"], str) and node["note"].strip() != "",
            f"note on {'.'.join(here)} must be a non-empty string",
        )
        out["note"] = node["note"].strip()


def _reject_duplicate_names(features: list[dict], path: tuple[str, ...]) -> None:
    seen: set[str] = set()
    for feature in features:
        name = feature["name"]
        _require(
            name not in seen,
            f"duplicate feature name {name!r} under {'.'.join(path) or '<top level>'}",
        )
        seen.add(name)


def _validate_disclosure(item: object) -> dict:
    if isinstance(item, str):
        _require(item.strip() != "", "disclosure sentence must not be empty")
        return {"summary": item.strip(), "ids": [], "issues": []}
    _require(isinstance(item, dict), "disclosure must be a string or an object")
    item = cast(dict, item)
    unknown = sorted(set(item) - DISCLOSURE_KEYS)
    _require(not unknown, f"unknown disclosure key(s): {', '.join(unknown)}")
    summary = item.get("summary")
    _require(
        isinstance(summary, str) and summary.strip() != "",
        "disclosure object needs a non-empty 'summary'",
    )
    raw_ids = item.get("ids", [])
    _require(isinstance(raw_ids, list), "disclosure ids must be a list of strings")
    ids: list[str] = []
    for record_id in cast(list, raw_ids):
        _require(
            isinstance(record_id, str) and record_id.strip() != "",
            f"disclosure ids must be non-empty strings: {record_id!r}",
        )
        ids.append(record_id)
    issues = _validate_issues(item.get("issues", []), "disclosure issues")
    return {"summary": cast(str, summary).strip(), "ids": ids, "issues": issues}


def _yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    _require(isinstance(value, str), f"cannot emit YAML scalar: {value!r}")
    value = cast(str, value)
    _require("---" not in value, f"YAML scalar may not contain '---': {value!r}")
    _require("\n" not in value, f"YAML scalar may not contain a newline: {value!r}")
    if PLAIN_SCALAR_RE.fullmatch(value) and value.lower() not in YAML_RESERVED:
        return value
    return json.dumps(value)


def _yaml_block(value: Any, indent: int) -> list[str]:
    if isinstance(value, dict):
        return _yaml_block_mapping(value, indent)
    _require(isinstance(value, list), f"cannot emit YAML for {value!r}")
    return _yaml_block_sequence(value, indent)


def _yaml_block_mapping(value: dict, indent: int) -> list[str]:
    pad = " " * indent
    lines: list[str] = []
    for key, item in value.items():
        key_text = _yaml_scalar(key)
        if isinstance(item, (dict, list)):
            _require(bool(item), f"cannot emit an empty YAML container for {key!r}")
            lines.append(f"{pad}{key_text}:")
            lines.extend(_yaml_block(item, indent if isinstance(item, list) else indent + 2))
        else:
            lines.append(f"{pad}{key_text}: {_yaml_scalar(item)}")
    return lines


def _yaml_block_sequence(value: list, indent: int) -> list[str]:
    pad = " " * indent
    lines: list[str] = []
    for item in value:
        if isinstance(item, dict):
            nested = _yaml_block(item, indent + 2)
            lines.append(f"{pad}- {nested[0][indent + 2 :]}")
            lines.extend(nested[1:])
        else:
            _require(not isinstance(item, list), "nested bare YAML sequences are not supported")
            lines.append(f"{pad}- {_yaml_scalar(item)}")
    return lines


def yaml_features(features: list[dict]) -> list[dict]:
    """Strip card-only annotations so the YAML matches the HF feature encoding."""

    return [_yaml_feature_node(feature) for feature in features]


def _yaml_feature_node(feature: dict) -> dict:
    node: dict = {"name": feature["name"]}
    if "dtype" in feature:
        node["dtype"] = feature["dtype"]
    elif "struct" in feature:
        node["struct"] = yaml_features(feature["struct"])
    else:
        child = feature["list"]
        node["list"] = child if isinstance(child, str) else yaml_features(child)
    return node


def metadata_yaml(declaration: dict) -> str:
    """Return the configs/dataset_info YAML block, or '' when omitted."""

    if not declaration["features"]:
        return ""
    patterns = declaration["data_files"]
    path: object = patterns[0] if len(patterns) == 1 else list(patterns)
    configs = [
        {
            "config_name": declaration["config_name"],
            "data_files": [{"split": declaration["split"], "path": path}],
        }
    ]
    lines = ["configs:"]
    lines.extend(_yaml_block(configs, 0))
    lines.append("dataset_info:")
    features = yaml_features(declaration["features"])
    if declaration["config_name"] == DEFAULT_CONFIG_NAME:
        lines.extend(_yaml_block({"features": features}, 2))
    else:
        lines.extend(
            _yaml_block([{"config_name": declaration["config_name"], "features": features}], 0)
        )
    return "\n".join(lines) + "\n"


def field_notes(features: list[dict], prefix: str = "") -> list[tuple[str, bool, str]]:
    """Return (dotted path, optional, note) for every annotated field."""

    rows: list[tuple[str, bool, str]] = []
    for feature in features:
        path = f"{prefix}{feature['name']}"
        if feature.get("optional") or feature.get("note"):
            rows.append((path, bool(feature.get("optional")), feature.get("note", "")))
        if "struct" in feature:
            rows.extend(field_notes(feature["struct"], f"{path}."))
        elif isinstance(feature.get("list"), list):
            rows.extend(field_notes(feature["list"], f"{path}[]."))
    return rows


def json_columns(features: list[dict], prefix: str = "") -> list[str]:
    """Return the dotted paths of every column declared as json."""

    columns: list[str] = []
    for feature in features:
        path = f"{prefix}{feature['name']}"
        if feature.get("dtype") == "json" or feature.get("list") == "json":
            columns.append(path)
        if "struct" in feature:
            columns.extend(json_columns(feature["struct"], f"{path}."))
        elif isinstance(feature.get("list"), list):
            columns.extend(json_columns(feature["list"], f"{path}[]."))
    return columns


def _issue_links(issues: list[int], issue_url: str) -> str:
    return ", ".join(f"[#{number}]({issue_url}/{number})" for number in issues)


def body_section(declaration: dict, issue_url: str = ISSUE_URL) -> str:
    """Render the card's viewer-schema Markdown section for a declared dataset."""

    lines = ["## Dataset viewer schema", "", _body_note(declaration, issue_url), ""]
    lines.extend(_body_schema_summary(declaration))
    lines.extend(_body_field_notes(declaration))
    lines.extend(_body_disclosures(declaration, issue_url))
    return "\n".join(lines)


def _body_note(declaration: dict, issue_url: str) -> str:
    note = declaration["note"]
    if declaration["issues"]:
        note = f"{note} Tracked in {_issue_links(declaration['issues'], issue_url)}."
    return note


def _body_schema_summary(declaration: dict) -> list[str]:
    if not declaration["features"]:
        return [
            (
                "No default `configs` / `dataset_info` block is declared for this "
                "dataset on purpose: the working viewer projection is not replaced by "
                "a raw config."
            ),
            "",
        ]
    patterns = ", ".join(f"`{pattern}`" for pattern in declaration["data_files"])
    lines = [
        (
            f"The `configs` / `dataset_info` metadata above declares config "
            f"`{declaration['config_name']}`, split `{declaration['split']}`, over "
            f"{patterns}. It is written by hand rather than inferred from the first "
            "shard, so the datasets-server can build a parquet index without any "
            "historical raw record being rewritten."
        ),
        "",
    ]
    columns = json_columns(declaration["features"])
    if columns:
        listed = ", ".join(f"`{column}`" for column in columns)
        lines.append(
            "Columns declared as `json` may differ in object keys or value "
            "types from record to record; they load without an Arrow cast "
            f"error: {listed}."
        )
        lines.append("")
    return lines


def _body_field_notes(declaration: dict) -> list[str]:
    rows = field_notes(declaration["features"])
    if not rows:
        return []
    lines = [
        (
            "Field notes. An optional field is absent on some records; every "
            "declared field is nullable, so it reads back as `null` there "
            "instead of breaking the cast."
        ),
        "",
        "| Field | Status | Note |",
        "|---|---|---|",
    ]
    for path, optional, note_text in rows:
        status = "optional" if optional else "present on every record"
        lines.append(f"| `{path}` | {status} | {note_text or '—'} |")
    lines.append("")
    return lines


def _body_disclosures(declaration: dict, issue_url: str) -> list[str]:
    if not declaration["disclosures"]:
        return []
    lines = ["### Known payload disclosures", ""]
    for disclosure in declaration["disclosures"]:
        text = disclosure["summary"]
        if disclosure["issues"]:
            text = f"{text} Tracked in {_issue_links(disclosure['issues'], issue_url)}."
        lines.append(f"- {text}")
        if disclosure["ids"]:
            listed = ", ".join(f"`{record_id}`" for record_id in disclosure["ids"])
            lines.append(f"  Record ids: {listed}.")
    lines.append("")
    return lines
