from __future__ import annotations

import json
import socket
import unittest
from unittest import mock

from dataset_card_validator.declaration import load_declaration
from dataset_card_validator.drift import check_drift, format_report_text, report_json
from dataset_card_validator.errors import InventoryError
from dataset_card_validator.inventory import build_inventory, load_inventory
from dataset_card_validator.readme import apply_declaration, render_readme
from tests.helpers import PASSING, clone, failing_paths, passing_paths


def expected_failing_report() -> dict:
    return {
        "version": 1,
        "dataset": "tutor-dialogues-drift",
        "ok": False,
        "findings": [
            {
                "code": "field_added",
                "scope": "card",
                "path": "language",
                "message": "field `language` (string) is declared but missing from README.md",
            },
            {
                "code": "field_added",
                "scope": "release",
                "path": "source_id",
                "message": "field `source_id` (string) appears in release files but is not declared",
            },
            {
                "code": "field_missing",
                "scope": "release",
                "path": "rubric",
                "message": "declared field `rubric` (string) does not appear in any release file",
            },
            {
                "code": "field_type_changed",
                "scope": "release",
                "path": "messages",
                "expected": "list<struct>",
                "actual": "list<struct> | string",
                "files": {"data/raw/train-r02.jsonl": "string"},
                "message": (
                    "field `messages` is declared list<struct> but observed list<struct> | string "
                    "in release files (data/raw/train-r02.jsonl: string)"
                ),
            },
            {
                "code": "split_count_mismatch",
                "scope": "release",
                "path": "train",
                "expected": 2,
                "actual": 1,
                "message": (
                    "split `train` has 1 file(s) in the inventory; the declaration's "
                    "data_files patterns cover 2 file(s) for it"
                ),
            },
            {
                "code": "split_count_mismatch",
                "scope": "release",
                "path": "validation",
                "expected": 0,
                "actual": 1,
                "message": "split `validation` has 1 file(s) in the inventory but is not declared",
            },
            {
                "code": "stale_glob",
                "scope": "release",
                "path": "data/raw/archive-*.jsonl",
                "message": "declared data_files pattern `data/raw/archive-*.jsonl` matches no release file",
            },
        ],
    }


class ExampleDriftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.passing = passing_paths()
        self.failing = failing_paths()
        self.passing_declaration = load_declaration(self.passing["declaration"])
        self.passing_readme = self.passing["readme"].read_text(encoding="utf-8")
        self.passing_inventory = load_inventory(self.passing["inventory"])
        self.failing_declaration = load_declaration(self.failing["declaration"])
        self.failing_readme = self.failing["readme"].read_text(encoding="utf-8")
        self.failing_inventory = load_inventory(self.failing["inventory"])

    def test_passing_card_has_no_findings(self) -> None:
        report = check_drift(self.passing_declaration, self.passing_readme, self.passing_inventory)
        self.assertEqual(
            report,
            {
                "version": 1,
                "dataset": "tutor-dialogues",
                "ok": True,
                "findings": [],
            },
        )
        self.assertIn("no schema drift found", format_report_text(report))
        expected_json = json.dumps(report, indent=2, sort_keys=True) + "\n"
        self.assertEqual(report_json(report), expected_json)

    def test_failing_two_shard_example_report_and_stable_json(self) -> None:
        report = check_drift(self.failing_declaration, self.failing_readme, self.failing_inventory)
        expected = expected_failing_report()
        self.assertEqual(report, expected)
        first_json = report_json(report)
        self.assertEqual(first_json, report_json(expected))
        self.assertEqual(first_json, json.dumps(expected, indent=2, sort_keys=True) + "\n")
        text = format_report_text(report)
        self.assertIn("tutor-dialogues-drift: 7 drift finding(s)", text)
        self.assertIn("field_type_changed: field `messages` is declared list<struct>", text)
        self.assertIn("stale_glob: declared data_files pattern `data/raw/archive-*.jsonl`", text)
        self.assertIn("split `validation` has 1 file(s)", text)

    def test_identical_inputs_are_unchanged(self) -> None:
        before = self.passing["readme"].read_bytes()
        first = check_drift(self.passing_declaration, self.passing_readme, self.passing_inventory)
        second = check_drift(self.passing_declaration, self.passing_readme, self.passing_inventory)
        self.assertEqual(report_json(first), report_json(second))
        self.assertEqual(self.passing["readme"].read_bytes(), before)
        self.assertEqual(
            apply_declaration(self.passing_readme, self.passing_declaration),
            self.passing_readme,
        )

    def test_check_is_offline(self) -> None:
        def forbidden(*args, **kwargs):
            raise AssertionError("network access attempted")

        with (
            mock.patch.object(socket, "socket", side_effect=forbidden),
            mock.patch.object(socket, "create_connection", side_effect=forbidden),
        ):
            passing_report = check_drift(
                self.passing_declaration, self.passing_readme, self.passing_inventory
            )
            failing_report = check_drift(
                self.failing_declaration, self.failing_readme, self.failing_inventory
            )
            inventory = build_inventory(PASSING, "tutor-dialogues")
        self.assertTrue(passing_report["ok"])
        self.assertFalse(failing_report["ok"])
        self.assertEqual(len(inventory.files), 2)


class CardDriftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.paths = passing_paths()
        self.declaration = load_declaration(self.paths["declaration"])
        self.readme = self.paths["readme"].read_text(encoding="utf-8")
        self.inventory = load_inventory(self.paths["inventory"])

    def test_card_added_missing_and_type_changes(self) -> None:
        changed = clone(self.declaration)
        changed["features"] = [
            feature for feature in changed["features"] if feature["name"] != "prompt"
        ]
        changed["features"].append({"name": "language", "dtype": "string"})
        for feature in changed["features"]:
            if feature["name"] == "messages":
                feature.pop("list")
                feature["dtype"] = "string"
        report = check_drift(changed, self.readme, self.inventory)
        card_findings = [finding for finding in report["findings"] if finding["scope"] == "card"]
        by_key = {(finding["code"], finding["path"]): finding for finding in card_findings}
        self.assertIn(("field_added", "language"), by_key)
        self.assertIn(("field_missing", "prompt"), by_key)
        self.assertIn(("field_type_changed", "messages"), by_key)
        self.assertNotIn(("field_type_changed", "messages[].role"), by_key)
        type_finding = by_key[("field_type_changed", "messages")]
        self.assertEqual(type_finding["expected"], "string")
        self.assertEqual(type_finding["actual"], "list<struct>")
        self.assertNotIn("card_out_of_date", {finding["code"] for finding in card_findings})

    def test_card_out_of_date_when_only_generated_prose_changes(self) -> None:
        changed = clone(self.declaration)
        changed["note"] = "A newly edited note that changes only the generated Markdown body."
        report = check_drift(changed, self.readme, self.inventory)
        self.assertEqual(
            [
                (finding["code"], finding["scope"], finding["path"])
                for finding in report["findings"]
            ],
            [("card_out_of_date", "card", "README.md")],
        )

    def test_missing_generated_section_reports_added_fields(self) -> None:
        plain_readme = "# Plain card\n\nNo generated schema yet.\n"
        report = check_drift(self.declaration, plain_readme, self.inventory)
        added = sorted(
            finding["path"]
            for finding in report["findings"]
            if finding["scope"] == "card" and finding["code"] == "field_added"
        )
        self.assertEqual(
            added,
            ["id", "messages", "prompt", "provenance", "tags"],
        )

    def test_rendered_card_matches_declaration(self) -> None:
        readme = render_readme(self.declaration, "# User card\n\nUser prose.\n")
        report = check_drift(self.declaration, readme, self.inventory)
        self.assertTrue(report["ok"], report["findings"])


class ReleaseDriftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.paths = passing_paths()
        self.declaration = load_declaration(self.paths["declaration"])
        self.readme = self.paths["readme"].read_text(encoding="utf-8")
        self.inventory = load_inventory(self.paths["inventory"])

    def test_stale_glob_and_unmatched_file(self) -> None:
        declaration = clone(self.declaration)
        declaration["data_files"] = ["data/raw/train-r01.jsonl", "data/raw/archive-*.jsonl"]
        inventory = clone(self.inventory)
        inventory.files.append(
            type(inventory.files[0])(
                path="data/raw/other.jsonl",
                split="train",
                records=0,
                fields={},
            )
        )
        report = check_drift(declaration, self.readme, inventory)
        findings = report["findings"]
        codes = {(finding["code"], finding["path"]) for finding in findings}
        self.assertIn(("stale_glob", "data/raw/archive-*.jsonl"), codes)
        self.assertIn(("unmatched_file", "data/raw/train-r02.jsonl"), codes)
        self.assertIn(("unmatched_file", "data/raw/other.jsonl"), codes)
        # train-r01 matched by the declaration; inventory has two train files.
        split_train = [
            finding
            for finding in findings
            if finding["code"] == "split_count_mismatch" and finding["path"] == "train"
        ]
        self.assertEqual(len(split_train), 1)
        self.assertEqual((split_train[0]["expected"], split_train[0]["actual"]), (1, 3))

    def test_split_count_mismatch_from_inventory_assignment(self) -> None:
        inventory = clone(self.inventory)
        for entry in inventory.files:
            if entry.path.endswith("train-r02.jsonl"):
                entry.split = "validation"
        report = check_drift(self.declaration, self.readme, inventory)
        splits = {
            finding["path"]: (finding["expected"], finding["actual"])
            for finding in report["findings"]
            if finding["code"] == "split_count_mismatch"
        }
        self.assertEqual(splits, {"train": (2, 1), "validation": (0, 1)})

    def test_disclosure_only_declaration_skips_release_checks(self) -> None:
        declaration = clone(self.declaration)
        declaration["features"] = []
        declaration["disclosures"] = [{"summary": "Disclosure only.", "ids": [], "issues": []}]
        readme = render_readme(declaration, "# Disclosure card\n")
        report = check_drift(declaration, readme, self.inventory)
        self.assertTrue(report["ok"], report["findings"])
        declaration["data_files"] = ["data/raw/missing-*.jsonl"]
        readme = render_readme(declaration, "# Disclosure card\n")
        report = check_drift(declaration, readme, self.inventory)
        self.assertTrue(report["ok"], report["findings"])

    def test_inventory_dataset_mismatch_is_an_input_error(self) -> None:
        inventory = clone(self.inventory)
        inventory.dataset = "other-dataset"
        with self.assertRaises(InventoryError):
            check_drift(self.declaration, self.readme, inventory)

    def test_release_missing_field_when_no_files(self) -> None:
        inventory = type(self.inventory)(dataset=self.inventory.dataset, files=[])
        report = check_drift(self.declaration, self.readme, inventory)
        missing = sorted(
            finding["path"]
            for finding in report["findings"]
            if finding["scope"] == "release" and finding["code"] == "field_missing"
        )
        self.assertEqual(
            missing,
            ["id", "messages", "prompt", "provenance", "tags"],
        )
        stale = [
            finding["path"] for finding in report["findings"] if finding["code"] == "stale_glob"
        ]
        self.assertEqual(stale, ["data/raw/train-*.jsonl"])


if __name__ == "__main__":
    unittest.main()
