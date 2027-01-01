"""Validate Factory v1 declarations and check their payload inventory."""

import json
import re
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

DTYPES = {"bool", "string", "int32", "int64", "float32", "float64", "json"}
KINDS = {"dtype", "list", "struct"}
KEYS = {
    "version",
    "dataset",
    "note",
    "issues",
    "features",
    "disclosures",
    "split",
    "config_name",
    "data_files",
}


class CardError(ValueError):
    """An invalid declaration or inventory."""


def _object(value, path, keys):
    if not isinstance(value, dict):
        raise CardError(f"{path}: expected an object")
    for key in value:
        if key not in keys:
            raise CardError(f"{path}.{key}: unknown key")


def _array(value, path):
    if not isinstance(value, list):
        raise CardError(f"{path}: expected a list")
    return enumerate(value)


def _text(value, path):
    if not isinstance(value, str) or not value.strip():
        raise CardError(f"{path}: expected non-empty text")
    if re.search(r"[\ud800-\udfff]", value):
        raise CardError(f"{path}: unpaired Unicode surrogate")
    return value.strip()


def _token(value, path, pattern=r"[a-z0-9][a-z0-9-]*"):
    if not isinstance(value, str) or not re.fullmatch(pattern, value) or "---" in value:
        raise CardError(f"{path}: expected {pattern} without '---', got {value!r}")
    return value


def _features(items, path, depth=1):
    if depth > 64:
        raise CardError(f"{path}: feature nesting exceeds 64 levels")
    seen = set()
    result = []
    for i, field in _array(items, path):
        at = f"{path}[{i}]"
        _object(field, at, KINDS | {"name", "optional", "note"})
        name = _token(field.get("name"), at + ".name", r"[A-Za-z_][A-Za-z0-9_-]*")
        if name in seen:
            raise CardError(f"{at}.name: duplicate field {name!r}")
        seen.add(name)
        kinds = KINDS.intersection(field)
        if len(kinds) != 1:
            raise CardError(
                f"{at} ({name}): expected exactly one of dtype, list, struct"
            )
        kind = kinds.pop()
        value = field[kind]
        if kind == "dtype" or (kind == "list" and isinstance(value, str)):
            if not isinstance(value, str) or value not in DTYPES:
                raise CardError(f"{at}.{kind} ({name}): unsupported type {value!r}")
        else:
            value = _features(value, f"{at}.{kind}", depth + 1)
            if not value:
                raise CardError(f"{at}.{kind}: expected at least one field")
        node = {"name": name, kind: value}
        if "optional" in field:
            if not isinstance(field["optional"], bool):
                raise CardError(f"{at}.optional: expected a boolean")
            node["optional"] = field["optional"]
        if "note" in field:
            node["note"] = _text(field["note"], at + ".note")
        result.append(node)
    return result


def _issues(numbers, path):
    for i, number in _array(numbers, path):
        if type(number) is not int or number < 1:
            raise CardError(f"{path}[{i}]: expected a positive issue number")
    return numbers


def _disclosure(item, path):
    if isinstance(item, str):
        item = {"summary": item}
    _object(item, path, {"summary", "ids", "issues"})
    return {
        "summary": _text(item.get("summary"), path + ".summary"),
        "issues": _issues(item.get("issues", []), path + ".issues"),
        "ids": [
            _text(v, f"{path}.ids[{i}]")
            for i, v in _array(item.get("ids", []), path + ".ids")
        ],
    }


def _patterns(raw):
    if isinstance(raw, str):
        raw = [raw]
    if not raw:
        raise CardError("$.data_files: expected at least one pattern")
    seen = set()
    for i, pattern in _array(raw, "$.data_files"):
        path = f"$.data_files[{i}]"
        _token(pattern, path, r"data/raw/[a-zA-Z0-9_*?./-]+")
        if ".." in pattern or any(
            part in ("", ".") or ("**" in part and part != "**")
            for part in pattern.split("/")
        ):
            raise CardError(f"{path}: invalid path segment or wildcard in {pattern!r}")
        if pattern in seen:
            raise CardError(f"{path}: duplicate pattern {pattern!r}")
        seen.add(pattern)
    return raw


# huggingface/datasets at 5ab545f9, data_files.py FILES_TO_IGNORE
EXPLICIT_BASENAMES = {
    "README.md",
    "config.json",
    "dataset_info.json",
    "dataset_infos.json",
    "dummy_data.zip",
    "dataset_dict.json",
}


def _visibility(path):
    # Datasets compares the counts requested by the glob with the matched path.
    return (
        # These names require a literal basename even under wildcard directories.
        path.name if path.name in EXPLICIT_BASENAMES else None,
        sum(part.startswith(".") for part in path.parts),
        sum(part.startswith("__") for part in path.parent.parts),
    )


def _coverage(patterns, inventory):
    if isinstance(inventory, (str, bytes)):
        raise CardError("inventory: expected an iterable of paths")
    try:
        paths = iter(inventory)
    except TypeError as exc:
        raise CardError("inventory: expected an iterable of paths") from exc
    visibility = {p: _visibility(PurePosixPath(p)) for p in patterns}
    matched = set()
    errors = []
    for i, name in enumerate(paths):
        if (
            not isinstance(name, str)
            or "\0" in name
            or not name.startswith("data/raw/")
            or "\\" in name
            or any(p in ("", ".", "..") for p in name.split("/"))
        ):
            raise CardError(
                f"inventory[{i}]: expected a data/raw/ file path, got {name!r}"
            )
        path = PurePosixPath(name)
        counts = _visibility(path)
        hits = [
            p
            for p in patterns
            if visibility[p] == counts and path.full_match(p, case_sensitive=True)
        ]
        if len(hits) > 1:
            errors.append(f"inventory[{i}]: multiple patterns cover {name!r}: {hits!r}")
        if not hits:
            errors.append(f"inventory[{i}]: no pattern covers {name!r}")
        matched.update(hits)
    for i, pattern in enumerate(patterns):
        if pattern not in matched:
            errors.append(f"$.data_files[{i}]: no file matches {pattern!r}")
    if errors:
        raise CardError("\n".join(errors))


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise CardError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def validate(path: str | Path, inventory: Iterable[str]) -> dict:
    """Load a JSON declaration and return its normalized fields after coverage checks."""
    path = Path(path)
    if path.suffix != ".json":
        raise CardError("expected a <dataset>.json declaration")
    try:
        raw = json.loads(
            path.read_text(encoding="utf-8"), object_pairs_hook=_unique_keys
        )
    except (ValueError, RecursionError) as exc:
        raise CardError(f"invalid JSON: {exc}") from exc
    _object(raw, "$", KEYS)
    if type(raw.get("version")) is not int or raw["version"] != 1:
        raise CardError("$.version: expected integer 1")
    if _token(raw.get("dataset"), "$.dataset") != path.stem:
        raise CardError(f"$.dataset: expected filename stem {path.stem!r}")
    card = {
        "version": 1,
        "dataset": path.stem,
        "note": _text(raw.get("note"), "$.note"),
        "issues": _issues(raw.get("issues", []), "$.issues"),
        "config_name": _token(raw.get("config_name", "default"), "$.config_name"),
        "split": _token(raw.get("split", "train"), "$.split", r"[a-z0-9]+"),
        "data_files": _patterns(raw.get("data_files", "data/raw/batch-*.jsonl")),
        "features": _features(raw.get("features", []), "$.features"),
        "disclosures": [
            _disclosure(v, f"$.disclosures[{i}]")
            for i, v in _array(raw.get("disclosures", []), "$.disclosures")
        ],
    }
    if card["split"] == "all":
        raise CardError("$.split: 'all' is reserved for the union of all splits")
    if card["features"]:
        _coverage(card["data_files"], inventory)
    return card
