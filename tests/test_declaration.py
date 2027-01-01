from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from dataset_card_validator.declaration import (
    body_section,
    load_declaration,
    metadata_yaml,
    validate_declaration,
)
from dataset_card_validator.errors import DeclarationError
from tests.helpers import passing_paths


def base_payload() -> dict:
    return {
        "version": 1,
        "dataset": "tutor-dialogues",
        "note": "Declared by hand because keys vary between batches.",
        "features": [
            {"name": "id", "dtype": "string"},
            {"name": "messages", "list": [{"name": "role", "dtype": "string"}]},
        ],
    }


class DeclarationValidationTests(unittest.TestCase):
    def test_loads_passing_declaration(self) -> None:
        declaration = load_declaration(passing_paths()["declaration"])
        self.assertEqual(declaration["dataset"], "tutor-dialogues")
        self.assertEqual(declaration["config_name"], "default")
        self.assertEqual(declaration["split"], "train")
        self.assertEqual(declaration["data_files"], ["data/raw/train-*.jsonl"])
        self.assertEqual(declaration["issues"], [12])
        self.assertEqual(declaration["features"][2]["list"][1]["name"], "content")
        self.assertEqual(
            declaration["features"][3]["note"],
            "key-bag: source and license on every record; seed on some",
        )

    def test_defaults_and_string_data_files(self) -> None:
        payload = base_payload()
        payload["data_files"] = "data/raw/part-*.jsonl"
        payload["features"] = []
        declaration = validate_declaration(payload, "tutor-dialogues")
        self.assertEqual(declaration["split"], "train")
        self.assertEqual(declaration["config_name"], "default")
        self.assertEqual(declaration["issues"], [])
        self.assertEqual(declaration["data_files"], ["data/raw/part-*.jsonl"])
        self.assertEqual(declaration["features"], [])

    def test_rejects_invalid_payloads(self) -> None:
        cases = []
        payload = base_payload()
        payload["unexpected"] = True
        cases.append(payload)
        payload = base_payload()
        payload["version"] = 2
        cases.append(payload)
        payload = base_payload()
        payload["dataset"] = "other-dataset"
        cases.append(payload)
        payload = base_payload()
        payload["note"] = "   "
        cases.append(payload)
        payload = base_payload()
        payload["features"].append({"name": "id", "dtype": "string"})
        cases.append(payload)
        payload = base_payload()
        payload["features"] = [{"name": "id", "dtype": "binary"}]
        cases.append(payload)
        payload = base_payload()
        payload["features"] = [{"name": "id", "dtype": "string", "list": "string"}]
        cases.append(payload)
        payload = base_payload()
        payload["features"] = [{"name": "meta", "struct": []}]
        cases.append(payload)
        payload = base_payload()
        payload["data_files"] = ["/data/raw/a.jsonl"]
        cases.append(payload)
        payload = base_payload()
        payload["data_files"] = ["data/raw/../a.jsonl"]
        cases.append(payload)
        payload = base_payload()
        payload["data_files"] = ["data/other/a.jsonl"]
        cases.append(payload)
        payload = base_payload()
        payload["data_files"] = ["data/raw/**bad.jsonl"]
        cases.append(payload)
        payload = base_payload()
        payload["data_files"] = ["data/raw/a.jsonl", "data/raw/a.jsonl"]
        cases.append(payload)
        payload = base_payload()
        payload["issues"] = [0]
        cases.append(payload)
        payload = base_payload()
        payload["disclosures"] = [{"summary": ""}]
        cases.append(payload)
        payload = base_payload()
        payload["disclosures"] = [{"summary": "ok", "ids": [""]}]
        cases.append(payload)
        for index, payload in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(DeclarationError):
                validate_declaration(payload, "tutor-dialogues")

    def test_filename_must_match_dataset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wrong-name.json"
            payload = base_payload()
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(DeclarationError, "does not match"):
                load_declaration(path)

    def test_unreadable_declaration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tutor-dialogues.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(DeclarationError):
                load_declaration(path)


class DeclarationRenderingTests(unittest.TestCase):
    def test_yaml_metadata_emits_configs_and_dataset_info(self) -> None:
        declaration = load_declaration(passing_paths()["declaration"])
        yaml_text = metadata_yaml(declaration)
        self.assertTrue(yaml_text.startswith("configs:\n"))
        self.assertIn("dataset_info:", yaml_text)
        self.assertIn('path: "data/raw/train-*.jsonl"', yaml_text)
        self.assertIn("- name: messages", yaml_text)
        self.assertIn("- name: content", yaml_text)
        self.assertNotIn("optional", yaml_text)
        self.assertNotIn("note", yaml_text)

    def test_disclosure_only_declaration_omits_yaml(self) -> None:
        payload = base_payload()
        payload["features"] = []
        payload["disclosures"] = ["Sixteen rows are dest-stamped gate wraps."]
        declaration = validate_declaration(payload, "tutor-dialogues")
        self.assertEqual(metadata_yaml(declaration), "")
        body = body_section(declaration)
        self.assertIn("No default `configs` / `dataset_info` block", body)
        self.assertIn("Sixteen rows are dest-stamped gate wraps.", body)

    def test_named_config_renders_sequence(self) -> None:
        payload = base_payload()
        payload["config_name"] = "dialogues"
        declaration = validate_declaration(payload, "tutor-dialogues")
        yaml_text = metadata_yaml(declaration)
        self.assertIn("config_name: dialogues", yaml_text)
        self.assertIn("dataset_info:", yaml_text)
        self.assertIn("- config_name: dialogues", yaml_text)

    def test_body_section_contains_schema_notes_and_disclosures(self) -> None:
        declaration = load_declaration(passing_paths()["declaration"])
        body = body_section(declaration)
        self.assertTrue(body.startswith("## Dataset viewer schema\n"))
        self.assertIn(
            "Tracked in [#12](https://github.com/rmems/synthetic-factory/issues/12).", body
        )
        self.assertIn("| `provenance` | present on every record |", body)
        self.assertIn("| `tags` | optional | present on 1 of 2 records |", body)
        self.assertIn("### Known payload disclosures", body)
        self.assertIn("One record is a tutorial transcript", body)


if __name__ == "__main__":
    unittest.main()
