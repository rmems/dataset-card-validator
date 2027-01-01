"""Local release inventory loading, validation, serialization, and builder."""

from __future__ import annotations

import glob as glob_module
import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from .declaration import DATASET_NAME_RE
from .errors import InventoryError, SchemaError
from .globutil import glob_matches
from .schema import flatten_nodes, infer_records, unflatten_nodes

DEFAULT_PATTERN = "data/raw/*.jsonl"


@dataclass
class InventoryFile:
    path: str
    split: str
    records: int
    fields: dict[str, str]


@dataclass
class Inventory:
    dataset: str
    files: list[InventoryFile]


def _require(condition: object, message: str) -> None:
    if not condition:
        raise InventoryError(message)


def _validate_relative_path(path: object, where: str) -> str:
    _require(
        isinstance(path, str) and path.strip() != "", f"{where} path must be a non-empty string"
    )
    path = path.strip()
    _require("\\" not in path, f"{where} path must be a POSIX repo-relative path: {path!r}")
    pure = PurePosixPath(path)
    _require(not pure.is_absolute(), f"{where} path must be relative: {path!r}")
    _require(".." not in pure.parts, f"{where} path must not contain '..': {path!r}")
    _require("." not in pure.parts, f"{where} path must not contain '.': {path!r}")
    return path


def validate_inventory(payload: object) -> Inventory:
    """Validate one parsed inventory payload and return it normalized."""

    _require(isinstance(payload, dict), "inventory must be a JSON object")
    payload = payload if isinstance(payload, dict) else {}
    unknown = sorted(set(payload) - {"version", "dataset", "files"})
    _require(not unknown, f"unknown inventory key(s): {', '.join(unknown)}")
    _require(payload.get("version") == 1, "inventory version must be 1")
    dataset = payload.get("dataset")
    _require(
        isinstance(dataset, str) and DATASET_NAME_RE.fullmatch(dataset) is not None,
        f"invalid inventory dataset name: {dataset!r}",
    )
    raw_files = payload.get("files")
    _require(isinstance(raw_files, list), "inventory files must be a list")
    files: list[InventoryFile] = []
    seen_paths: set[str] = set()
    for index, item in enumerate(raw_files if isinstance(raw_files, list) else []):
        where = f"inventory files[{index}]"
        _require(isinstance(item, dict), f"{where} must be an object")
        item_dict: dict[str, Any] = item if isinstance(item, dict) else {}
        unknown_keys = sorted(set(item_dict) - {"path", "split", "records", "fields"})
        _require(not unknown_keys, f"{where} has unknown key(s): {', '.join(unknown_keys)}")
        for required in ("path", "split", "records", "fields"):
            _require(required in item_dict, f"{where} is missing {required!r}")
        path = _validate_relative_path(item_dict["path"], where)
        _require(path not in seen_paths, f"duplicate inventory file path: {path!r}")
        seen_paths.add(path)
        split = item_dict["split"]
        _require(
            isinstance(split, str) and DATASET_NAME_RE.fullmatch(split) is not None,
            f"{where} split is invalid: {split!r}",
        )
        records = item_dict["records"]
        _require(
            isinstance(records, int) and not isinstance(records, bool) and records >= 0,
            f"{where} records must be a non-negative integer: {records!r}",
        )
        fields = item_dict["fields"]
        _require(isinstance(fields, dict), f"{where} fields must be an object")
        try:
            unflatten_nodes(fields)
        except SchemaError as exc:
            raise InventoryError(f"{where} fields are invalid: {exc}") from exc
        files.append(InventoryFile(path=path, split=split, records=records, fields=dict(fields)))
    files.sort(key=lambda entry: entry.path)
    return Inventory(dataset=dataset, files=files)


def load_inventory(path: str | Path) -> Inventory:
    """Read and validate one inventory JSON file."""

    inventory_path = Path(path)
    try:
        raw = json.loads(inventory_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InventoryError(f"cannot read inventory {inventory_path}: {exc}") from exc
    return validate_inventory(raw)


def inventory_payload(inventory: Inventory) -> dict:
    return {
        "version": 1,
        "dataset": inventory.dataset,
        "files": [
            {
                "path": entry.path,
                "split": entry.split,
                "records": entry.records,
                "fields": dict(sorted(entry.fields.items())),
            }
            for entry in sorted(inventory.files, key=lambda item: item.path)
        ],
    }


def dump_inventory(inventory: Inventory) -> str:
    """Serialize an inventory to stable, sorted JSON."""

    return json.dumps(inventory_payload(inventory), indent=2, sort_keys=True) + "\n"


def _select_files(root: Path, patterns: list[str]) -> list[str]:
    for pattern in patterns:
        _validate_relative_path(pattern, "inventory pattern")
    root_resolved = root.resolve()
    selected: set[str] = set()
    for pattern in patterns:
        for match in glob_module.glob(str(root / pattern), recursive=True):
            candidate = Path(match)
            if candidate.is_symlink() or not candidate.is_file():
                continue
            resolved = candidate.resolve()
            try:
                relative = resolved.relative_to(root_resolved).as_posix()
            except ValueError:
                continue
            if glob_matches(relative, pattern):
                selected.add(relative)
    return sorted(selected)


def _read_records(release_file: Path) -> list[Any]:
    try:
        text = release_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise InventoryError(f"cannot read release file {release_file}: {exc}") from exc
    records: list[Any] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if line.strip() == "":
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InventoryError(
                f"invalid JSONL in {release_file} line {line_number}: {exc}"
            ) from exc
        if not isinstance(record, dict):
            raise InventoryError(
                f"release record in {release_file} line {line_number} must be a JSON object"
            )
        records.append(record)
    return records


def build_inventory(
    root: str | Path,
    dataset: str,
    split: str = "train",
    patterns: list[str] | None = None,
) -> Inventory:
    """Build an inventory from local release JSONL files under root."""

    _require(
        isinstance(dataset, str) and DATASET_NAME_RE.fullmatch(dataset) is not None,
        f"invalid inventory dataset name: {dataset!r}",
    )
    _require(
        isinstance(split, str) and DATASET_NAME_RE.fullmatch(split) is not None,
        f"invalid split name: {split!r}",
    )
    root_path = Path(root)
    _require(root_path.is_dir(), f"release root is not a directory: {root_path}")
    pattern_list = list(patterns) if patterns else [DEFAULT_PATTERN]
    files: list[InventoryFile] = []
    for relative in _select_files(root_path, pattern_list):
        release_file = root_path / relative
        records = _read_records(release_file)
        schema = infer_records(records)
        fields = flatten_nodes(schema, "")
        files.append(InventoryFile(path=relative, split=split, records=len(records), fields=fields))
    return Inventory(dataset=dataset, files=files)
