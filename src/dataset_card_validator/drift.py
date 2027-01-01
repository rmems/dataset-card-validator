"""Offline drift comparison across a declaration, a README, and a release inventory."""

from __future__ import annotations

import json

from .errors import InventoryError, SchemaError
from .globutil import glob_matches
from .inventory import Inventory
from .readme import apply_declaration, readme_schema
from .schema import (
    TypeNode,
    declaration_schema,
    diff_schemas,
    merge_nodes,
    nodes_by_path,
    unflatten_nodes,
)


def _finding(code: str, scope: str, path: str, message: str, **extra: object) -> dict:
    item: dict = {"code": code, "scope": scope, "path": path, "message": message}
    for key, value in extra.items():
        if value is not None:
            item[key] = value
    return item


def _release_findings(
    declaration: dict,
    declared_schema: TypeNode,
    inventory: Inventory,
) -> list[dict]:
    findings: list[dict] = []
    per_file_nodes: dict[str, dict[str, TypeNode]] = {}
    observed_root = TypeNode(kinds={"struct"})
    for entry in sorted(inventory.files, key=lambda item: item.path):
        try:
            file_root = unflatten_nodes(entry.fields)
        except SchemaError as exc:
            raise InventoryError(
                f"invalid fields for inventory file {entry.path!r}: {exc}"
            ) from exc
        observed_root = merge_nodes(observed_root, file_root)
        per_file_nodes[entry.path] = nodes_by_path(file_root)
    findings.extend(
        diff_schemas(
            declared_schema,
            observed_root,
            scope="release",
            per_file_nodes=per_file_nodes,
        )
    )

    patterns = declaration["data_files"]
    paths = sorted(entry.path for entry in inventory.files)
    for pattern in patterns:
        if not any(glob_matches(path, pattern) for path in paths):
            findings.append(
                _finding(
                    "stale_glob",
                    "release",
                    pattern,
                    f"declared data_files pattern `{pattern}` matches no release file",
                )
            )
    for path in paths:
        if not any(glob_matches(path, pattern) for pattern in patterns):
            findings.append(
                _finding(
                    "unmatched_file",
                    "release",
                    path,
                    f"release file `{path}` is not matched by any declared data_files pattern",
                )
            )

    declared_split = declaration["split"]
    matched_files = [
        entry
        for entry in inventory.files
        if any(glob_matches(entry.path, pattern) for pattern in patterns)
    ]
    declared_counts = {declared_split: len(matched_files)}
    inventory_counts: dict[str, int] = {}
    for entry in inventory.files:
        inventory_counts[entry.split] = inventory_counts.get(entry.split, 0) + 1
    for split in sorted(set(declared_counts) | set(inventory_counts)):
        expected = declared_counts.get(split, 0)
        actual = inventory_counts.get(split, 0)
        if expected == actual:
            continue
        if split in declared_counts:
            message = (
                f"split `{split}` has {actual} file(s) in the inventory; "
                f"the declaration's data_files patterns cover {expected} file(s) for it"
            )
        else:
            message = f"split `{split}` has {actual} file(s) in the inventory but is not declared"
        findings.append(
            _finding(
                "split_count_mismatch",
                "release",
                split,
                message,
                expected=expected,
                actual=actual,
            )
        )
    return findings


def check_drift(
    declaration: dict,
    readme_text: str,
    inventory: Inventory,
    readme_label: str = "README.md",
) -> dict:
    """Compare a declaration with an existing README and a release inventory."""

    if inventory.dataset != declaration["dataset"]:
        raise InventoryError(
            f"inventory dataset {inventory.dataset!r} does not match declaration dataset "
            f"{declaration['dataset']!r}"
        )
    findings: list[dict] = []
    declared_schema = declaration_schema(declaration["features"])
    readme_root = readme_schema(readme_text, declaration["config_name"])
    card_findings = diff_schemas(
        declared_schema,
        readme_root,
        scope="card",
        readme_label=readme_label,
    )
    findings.extend(card_findings)
    if not card_findings:
        rendered = apply_declaration(readme_text, declaration)
        if rendered != readme_text:
            findings.append(
                _finding(
                    "card_out_of_date",
                    "card",
                    readme_label,
                    f"{readme_label} generated sections differ from the rendered declaration; run render to update it",
                )
            )
    if declaration["features"]:
        findings.extend(_release_findings(declaration, declared_schema, inventory))
    findings.sort(key=lambda item: (item["scope"], item["code"], item["path"], item["message"]))
    return {
        "version": 1,
        "dataset": declaration["dataset"],
        "ok": not findings,
        "findings": findings,
    }


def report_json(report: dict) -> str:
    """Serialize a drift report to stable, sorted JSON."""

    return json.dumps(report, indent=2, sort_keys=True) + "\n"


def format_report_text(report: dict) -> str:
    """Format a drift report for terminal and CI log output."""

    findings = report["findings"]
    if not findings:
        return f"{report['dataset']}: no schema drift found\n"
    lines = [f"{report['dataset']}: {len(findings)} drift finding(s)"]
    for finding in findings:
        lines.append(f"- [{finding['scope']}] {finding['code']}: {finding['message']}")
    return "\n".join(lines) + "\n"
