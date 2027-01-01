"""Shared paths and builders for the test suite."""

from __future__ import annotations

import copy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
PASSING = EXAMPLES / "passing-card"
FAILING = EXAMPLES / "failing-two-shard"


def passing_paths() -> dict[str, Path]:
    return {
        "declaration": PASSING / "config" / "card-schemas" / "tutor-dialogues.json",
        "readme": PASSING / "README.md",
        "inventory": PASSING / "inventory.json",
        "root": PASSING,
    }


def failing_paths() -> dict[str, Path]:
    return {
        "declaration": FAILING / "config" / "card-schemas" / "tutor-dialogues-drift.json",
        "readme": FAILING / "README.md",
        "inventory": FAILING / "inventory.json",
        "root": FAILING,
    }


def clone(value):
    return copy.deepcopy(value)
