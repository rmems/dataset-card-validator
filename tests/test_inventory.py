from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from dataset_card_validator.errors import InventoryError
from dataset_card_validator.inventory import (
    Inventory,
    InventoryFile,
    build_inventory,
    dump_inventory,
    load_inventory,
    validate_inventory,
)
from tests.helpers import PASSING, passing_paths


class InventoryBuilderTests(unittest.TestCase):
    def test_builds_inventory_from_example_release(self) -> None:
        inventory = build_inventory(PASSING, "tutor-dialogues")
        self.assertEqual(inventory.dataset, "tutor-dialogues")
        self.assertEqual(
            [entry.path for entry in inventory.files],
            [
                "data/raw/train-r01.jsonl",
                "data/raw/train-r02.jsonl",
            ],
        )
        self.assertEqual([entry.records for entry in inventory.files], [1, 1])
        self.assertEqual([entry.split for entry in inventory.files], ["train", "train"])
        first = inventory.files[0]
        self.assertEqual(first.fields["messages"], "list<struct>")
        self.assertEqual(first.fields["messages[].role"], "string")
        self.assertEqual(first.fields["provenance"], "struct")
        self.assertEqual(inventory.files[1].fields["provenance.seed"], "int")
        self.assertNotIn("tags", inventory.files[1].fields)

    def test_inventory_matches_committed_example_file(self) -> None:
        inventory = build_inventory(PASSING, "tutor-dialogues")
        committed = passing_paths()["inventory"].read_text(encoding="utf-8")
        self.assertEqual(dump_inventory(inventory), committed)

    def test_default_pattern_does_not_cover_nested_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data" / "raw" / "nested").mkdir(parents=True)
            (root / "data" / "raw" / "batch-r01.jsonl").write_text(
                json.dumps({"id": "a"}) + "\n", encoding="utf-8"
            )
            (root / "data" / "raw" / "nested" / "batch-r02.jsonl").write_text(
                json.dumps({"id": "b"}) + "\n", encoding="utf-8"
            )
            inventory = build_inventory(root, "demo-dataset")
            self.assertEqual(
                [entry.path for entry in inventory.files], ["data/raw/batch-r01.jsonl"]
            )
            recursive = build_inventory(root, "demo-dataset", patterns=["data/raw/**/*.jsonl"])
            self.assertEqual(
                [entry.path for entry in recursive.files],
                ["data/raw/batch-r01.jsonl", "data/raw/nested/batch-r02.jsonl"],
            )

    def test_build_rejects_bad_release_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "data" / "raw"
            raw.mkdir(parents=True)
            (raw / "batch-r01.jsonl").write_text("{not json}\n", encoding="utf-8")
            with self.assertRaisesRegex(InventoryError, "invalid JSONL"):
                build_inventory(root, "demo-dataset")
            (raw / "batch-r01.jsonl").write_text('["not", "object"]\n', encoding="utf-8")
            with self.assertRaisesRegex(InventoryError, "must be a JSON object"):
                build_inventory(root, "demo-dataset")

    def test_build_rejects_escaping_pattern(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(InventoryError):
                build_inventory(tmp, "demo-dataset", patterns=["../outside.jsonl"])
            with self.assertRaises(InventoryError):
                build_inventory(tmp, "demo-dataset", patterns=["/etc/hosts"])
            with self.assertRaises(InventoryError):
                build_inventory(tmp, "BadDataset")

    def test_build_ignores_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = root / "data" / "raw"
            raw.mkdir(parents=True)
            real = root / "outside.jsonl"
            real.write_text(json.dumps({"id": "a"}) + "\n", encoding="utf-8")
            (raw / "batch-r01.jsonl").symlink_to(real)
            inventory = build_inventory(root, "demo-dataset")
            self.assertEqual(inventory.files, [])


class InventoryValidationTests(unittest.TestCase):
    def base_payload(self) -> dict:
        return {
            "version": 1,
            "dataset": "tutor-dialogues",
            "files": [
                {
                    "path": "data/raw/train-r01.jsonl",
                    "split": "train",
                    "records": 2,
                    "fields": {
                        "id": "string",
                        "messages": "list<struct>",
                        "messages[]": "struct",
                        "messages[].role": "string",
                    },
                }
            ],
        }

    def test_round_trip_dump_and_load(self) -> None:
        payload = self.base_payload()
        inventory = validate_inventory(payload)
        dumped = dump_inventory(inventory)
        self.assertTrue(dumped.endswith("\n"))
        self.assertEqual(dumped, dump_inventory(inventory))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "inventory.json"
            path.write_text(dumped, encoding="utf-8")
            loaded = load_inventory(path)
        self.assertEqual(loaded, inventory)
        self.assertEqual(json.loads(dumped)["files"][0]["path"], "data/raw/train-r01.jsonl")

    def test_rejects_invalid_payloads(self) -> None:
        cases = []
        payload = self.base_payload()
        payload["version"] = 2
        cases.append(payload)
        payload = self.base_payload()
        payload["dataset"] = "BadDataset"
        cases.append(payload)
        payload = self.base_payload()
        payload["unknown"] = 1
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["path"] = "/abs/path.jsonl"
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["path"] = "data/../escape.jsonl"
        cases.append(payload)
        payload = self.base_payload()
        payload["files"].append(dict(payload["files"][0]))
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["records"] = -1
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["records"] = True
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["split"] = "Train Set"
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["fields"] = {"id": "binary"}
        cases.append(payload)
        payload = self.base_payload()
        payload["files"][0]["fields"] = {"missing.parent": "string"}
        cases.append(payload)
        payload = self.base_payload()
        del payload["files"][0]["fields"]
        cases.append(payload)
        for index, payload in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(InventoryError):
                validate_inventory(payload)

    def test_inventory_with_no_files_is_allowed(self) -> None:
        inventory = validate_inventory({"version": 1, "dataset": "tutor-dialogues", "files": []})
        self.assertEqual(inventory, Inventory(dataset="tutor-dialogues", files=[]))
        self.assertIsInstance(InventoryFile("data/raw/a.jsonl", "train", 0, {}), InventoryFile)


if __name__ == "__main__":
    unittest.main()
