"""Validate dataset card declarations and check their payload inventory."""

import json
import re
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

DTYPES = {"bool", "string", "int32", "int64", "float32", "float64", "json"}
KINDS = {"dtype", "list", "struct"}
KEYS = {
    "version",
    "dataset",
    "profile",
    "note",
    "issues",
    "issues_url",
    "features",
    "disclosures",
    "split",
    "splits",
    "config_name",
    "data_files",
}
PROFILES = {
    "factory": {
        "root": "data/raw/",
        "split": "train",
        "data_files": "data/raw/batch-*.jsonl",
        "issues_url": "https://github.com/rmems/synthetic-factory/issues",
    },
    "portable": {
        "root": None,
        "split": "train",
        "data_files": None,
        "issues_url": None,
    },
}
SEGMENT_RE = re.compile(r"[A-Za-z0-9_*?.-]+")
ISSUES_URL_RE = re.compile(r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?:/[A-Za-z0-9._~-]+)*")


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


def _url(value, path):
    if not isinstance(value, str) or ISSUES_URL_RE.fullmatch(value) is None:
        raise CardError(
            f"{path}: expected an https URL without query or trailing slash, "
            f"got {value!r}"
        )
    return value


def _patterns(raw, path, root, seen):
    if isinstance(raw, str):
        raw = [raw]
    if not raw:
        raise CardError(f"{path}: expected at least one pattern")
    for i, pattern in _array(raw, path):
        at = f"{path}[{i}]"
        if not isinstance(pattern, str) or not pattern:
            raise CardError(f"{at}: invalid path segment or wildcard in {pattern!r}")
        if root is not None and not pattern.startswith(root):
            raise CardError(f"{at}: expected a path under {root!r}, got {pattern!r}")
        for segment in pattern.split("/"):
            if segment in ("", ".", ".."):
                raise CardError(
                    f"{at}: invalid path segment or wildcard in {pattern!r}"
                )
            if segment != "**" and (
                "**" in segment or SEGMENT_RE.fullmatch(segment) is None
            ):
                raise CardError(
                    f"{at}: invalid path segment or wildcard in {pattern!r}"
                )
        if pattern in seen:
            raise CardError(f"{at}: duplicate pattern {pattern!r}")
        seen[pattern] = at
    return raw


def _split_name(value, path):
    if not isinstance(value, str) or re.fullmatch(r"[a-z0-9]+", value) is None:
        raise CardError(f"{path}: expected [a-z0-9]+, got {value!r}")
    if value == "all":
        raise CardError(f"{path}: 'all' is reserved for the union of all splits")
    return value


def _splits(raw, profile, seen):
    if not isinstance(raw, dict) or not raw:
        raise CardError("$.splits: expected a non-empty object of split paths")
    splits = []
    labels = []
    for name, raw_patterns in raw.items():
        at = f"$.splits.{name}"
        _split_name(name, "$.splits")
        patterns = _patterns(raw_patterns, at, profile["root"], seen)
        splits.append({"split": name, "data_files": patterns})
        labels.append([f"{at}[{i}]" for i in range(len(patterns))])
    return splits, labels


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


def _coverage(splits, labels, inventory, profile):
    if isinstance(inventory, (str, bytes)):
        raise CardError("inventory: expected an iterable of paths")
    try:
        paths = iter(inventory)
    except TypeError as exc:
        raise CardError("inventory: expected an iterable of paths") from exc
    entries = []
    for entry, entry_labels in zip(splits, labels):
        entries.extend(
            (entry["split"], pattern, label)
            for pattern, label in zip(entry["data_files"], entry_labels)
        )
    visibility = {
        (split, pattern): _visibility(PurePosixPath(pattern))
        for split, pattern, _ in entries
    }
    root = profile["root"]
    matched = set()
    errors = []
    for i, name in enumerate(paths):
        if (
            not isinstance(name, str)
            or "\0" in name
            or "\\" in name
            or name.startswith("/")
            or any(p in ("", ".", "..") for p in name.split("/"))
            or (root is not None and not name.startswith(root))
        ):
            if root is not None:
                expected = f"{root} file path"
            else:
                expected = "repository-relative path"
            raise CardError(f"inventory[{i}]: expected a {expected}, got {name!r}")
        path = PurePosixPath(name)
        counts = _visibility(path)
        hits = [
            (split, pattern)
            for split, pattern, _ in entries
            if visibility[(split, pattern)] == counts
            and path.full_match(pattern, case_sensitive=True)
        ]
        if not hits:
            errors.append(f"inventory[{i}]: no pattern covers {name!r}")
            continue
        matched.update(hits)
        split_names = list(dict.fromkeys(split for split, _ in hits))
        if len(split_names) > 1:
            errors.append(
                f"inventory[{i}]: multiple splits cover {name!r}: {split_names!r}"
            )
        elif len(hits) > 1:
            errors.append(
                f"inventory[{i}]: multiple patterns cover {name!r}: "
                f"{[pattern for _, pattern in hits]!r}"
            )
    for split, pattern, label in entries:
        if (split, pattern) not in matched:
            errors.append(f"{label}: no file matches {pattern!r}")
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
    note = _text(raw.get("note"), "$.note")
    issues = _issues(raw.get("issues", []), "$.issues")
    config_name = _token(raw.get("config_name", "default"), "$.config_name")
    profile_name = raw.get("profile", "factory")
    if not isinstance(profile_name, str) or profile_name not in PROFILES:
        raise CardError(f"$.profile: unknown profile {profile_name!r}")
    profile = PROFILES[profile_name]
    if "issues_url" in raw:
        issues_url = _url(raw["issues_url"], "$.issues_url")
    else:
        issues_url = profile["issues_url"]
    if "splits" in raw and ("split" in raw or "data_files" in raw):
        raise CardError("$.splits: cannot be combined with split or data_files")
    seen = {}
    if "splits" in raw:
        splits, labels = _splits(raw["splits"], profile, seen)
    else:
        split = _split_name(raw.get("split", profile["split"]), "$.split")
        raw_files = raw.get("data_files", profile["data_files"])
        if raw_files is None:
            raise CardError("$.data_files: expected at least one pattern")
        patterns = _patterns(raw_files, "$.data_files", profile["root"], seen)
        splits = [{"split": split, "data_files": patterns}]
        labels = [[f"$.data_files[{i}]" for i in range(len(patterns))]]
    card = {
        "version": 1,
        "dataset": path.stem,
        "profile": profile_name,
        "issues_url": issues_url,
        "note": note,
        "issues": issues,
        "config_name": config_name,
        "splits": splits,
        "features": _features(raw.get("features", []), "$.features"),
        "disclosures": [
            _disclosure(v, f"$.disclosures[{i}]")
            for i, v in _array(raw.get("disclosures", []), "$.disclosures")
        ],
    }
    if card["features"]:
        _coverage(card["splits"], labels, inventory, profile)
    return card
