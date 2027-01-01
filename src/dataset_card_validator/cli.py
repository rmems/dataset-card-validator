"""Check a local card declaration and optionally render it to stdout."""

import argparse
import os
import sys
from pathlib import Path

from . import CardError, markdown, metadata_yaml, validate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("declaration", type=Path)
    parser.add_argument(
        "inventory", type=Path, help="UTF-8 file with one data/raw/ path per line"
    )
    parser.add_argument(
        "--format", choices=("check", "yaml", "markdown"), default="check"
    )
    args = parser.parse_args()
    try:
        files = args.inventory.read_text(encoding="utf-8").splitlines()
        card = validate(args.declaration, files)
        if args.format != "check":
            render = markdown if args.format == "markdown" else metadata_yaml
            try:
                sys.stdout.buffer.write(render(card).encode("utf-8"))
                sys.stdout.buffer.flush()
            except OSError:
                # Prevent a second failed flush at interpreter shutdown (exit 120).
                with open(os.devnull, "wb") as sink:
                    os.dup2(sink.fileno(), sys.stdout.fileno())
                raise
    except CardError as exc:
        print(f"{args.declaration}: {exc}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError) as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0
