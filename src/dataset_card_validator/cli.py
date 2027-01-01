"""Command line interface for offline dataset card drift checks."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .declaration import load_declaration
from .drift import check_drift, format_report_text, report_json
from .errors import CardValidationError
from .inventory import build_inventory, dump_inventory, load_inventory
from .readme import apply_declaration

EXIT_OK = 0
EXIT_DRIFT = 1
EXIT_INPUT_ERROR = 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dataset-card-validator",
        description=(
            "Offline drift checks for Hugging Face dataset card declarations, "
            "existing READMEs, and local release inventories."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check = subparsers.add_parser(
        "check",
        help="Compare a declaration, README, and inventory for schema drift.",
    )
    check.add_argument("--declaration", required=True, help="Path to <dataset>.json declaration.")
    check.add_argument("--readme", required=True, help="Path to the existing README.md card.")
    check.add_argument("--inventory", required=True, help="Path to the release inventory JSON.")
    check.add_argument("--format", choices=("text", "json"), default="text", help="Report format.")
    check.add_argument(
        "--output",
        help="Write the report to this path instead of stdout.",
    )

    render = subparsers.add_parser(
        "render",
        help="Update generated README sections while preserving user-written Markdown.",
    )
    render.add_argument("--declaration", required=True, help="Path to <dataset>.json declaration.")
    render.add_argument("--readme", required=True, help="Path to the README.md card to update.")
    render.add_argument(
        "--check",
        action="store_true",
        help="Do not write; exit 1 when the README is out of date.",
    )

    inventory = subparsers.add_parser(
        "inventory",
        help="Build a stable inventory JSON from local release JSONL files.",
    )
    inventory.add_argument("--root", required=True, help="Local release repository root.")
    inventory.add_argument("--dataset", required=True, help="Hub dataset name.")
    inventory.add_argument("--output", required=True, help="Path to write the inventory JSON.")
    inventory.add_argument("--split", default="train", help="Split assigned to every matched file.")
    inventory.add_argument(
        "--pattern",
        action="append",
        dest="patterns",
        default=None,
        help="Repo-relative glob to select release files; repeatable (default: data/raw/*.jsonl).",
    )
    return parser


def _read_text(path: str) -> str:
    return Path(path).read_text(encoding="utf-8")


def _run_check(args: argparse.Namespace) -> int:
    declaration = load_declaration(args.declaration)
    readme_text = _read_text(args.readme)
    inventory = load_inventory(args.inventory)
    report = check_drift(declaration, readme_text, inventory, readme_label=Path(args.readme).name)
    output = report_json(report) if args.format == "json" else format_report_text(report)
    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    return EXIT_OK if report["ok"] else EXIT_DRIFT


def _run_render(args: argparse.Namespace) -> int:
    declaration = load_declaration(args.declaration)
    readme_path = Path(args.readme)
    readme_text = readme_path.read_text(encoding="utf-8")
    rendered = apply_declaration(readme_text, declaration)
    if args.check:
        if rendered == readme_text:
            sys.stdout.write(f"{args.readme}: up to date\n")
            return EXIT_OK
        sys.stdout.write(f"{args.readme}: out of date; run render to update\n")
        return EXIT_DRIFT
    if rendered == readme_text:
        sys.stdout.write(f"{args.readme}: unchanged\n")
        return EXIT_OK
    readme_path.write_text(rendered, encoding="utf-8")
    sys.stdout.write(f"{args.readme}: updated\n")
    return EXIT_OK


def _run_inventory(args: argparse.Namespace) -> int:
    inventory = build_inventory(
        args.root,
        args.dataset,
        split=args.split,
        patterns=args.patterns,
    )
    Path(args.output).write_text(dump_inventory(inventory), encoding="utf-8")
    sys.stdout.write(f"{args.output}: wrote {len(inventory.files)} file(s)\n")
    return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            return _run_check(args)
        if args.command == "render":
            return _run_render(args)
        if args.command == "inventory":
            return _run_inventory(args)
    except (CardValidationError, OSError, UnicodeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return EXIT_INPUT_ERROR
    parser.error("unknown command")
    return EXIT_INPUT_ERROR
