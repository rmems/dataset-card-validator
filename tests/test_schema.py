from __future__ import annotations

import unittest

from dataset_card_validator.errors import InventoryError, SchemaError
from dataset_card_validator.schema import (
    declaration_schema,
    diff_schemas,
    flatten_nodes,
    format_type,
    infer_records,
    is_compatible,
    nodes_by_path,
    parse_type,
    unflatten_nodes,
)


def sample_features() -> list[dict]:
    return [
        {"name": "id", "dtype": "string"},
        {
            "name": "steps",
            "list": [
                {"name": "n", "dtype": "int64"},
                {"name": "tool_call", "struct": [{"name": "name", "dtype": "string"}]},
            ],
        },
        {"name": "meta", "dtype": "json"},
    ]


def sample_records() -> list[dict]:
    return [
        {
            "id": "r1",
            "steps": [{"n": 1, "tool_call": {"name": "search"}}],
            "meta": {"round": 1, "kind": "raw"},
            "extra": 2.5,
        },
        {
            "id": "r2",
            "steps": [{"n": 2, "tool_call": {"name": "read", "args_len": 3}}],
            "meta": {"round": 2, "seed": 7},
        },
    ]


class SchemaNormalizationTests(unittest.TestCase):
    def test_declaration_schema_and_flatten_round_trip(self) -> None:
        root = declaration_schema(sample_features())
        flat = flatten_nodes(root)
        self.assertEqual(flat["steps"], "list<struct>")
        self.assertEqual(flat["steps[]"], "struct")
        self.assertEqual(flat["steps[].n"], "int")
        self.assertEqual(flat["steps[].tool_call"], "struct")
        self.assertEqual(flat["steps[].tool_call.name"], "string")
        rebuilt = unflatten_nodes(flat)
        self.assertEqual(flatten_nodes(rebuilt), flat)

    def test_type_parser_and_formatter(self) -> None:
        for text in (
            "string",
            "bool",
            "int",
            "float",
            "json",
            "struct",
            "null",
            "unknown",
            "list<string>",
            "list<struct>",
            "list<struct> | string",
            "int | string",
            "list<int | string>",
            "list<unknown>",
        ):
            with self.subTest(text=text):
                self.assertEqual(format_type(parse_type(text)), text)
        for bad in ("", "binary", "list", "list<>", "list<string", "string |", "string>", 3):
            with self.subTest(bad=bad), self.assertRaises(SchemaError):
                parse_type(bad)  # type: ignore[arg-type]

    def test_unflatten_rejects_malformed_fields(self) -> None:
        bad_inputs = [
            {"": "string"},
            {"../x": "string"},
            {"a..b": "string"},
            {"a.b": "string"},
            {"a": "string", "a.b": "string"},
            {"a": "string", "a[]": "int"},
            {"a": "binary"},
        ]
        for fields in bad_inputs:
            with self.subTest(fields=fields), self.assertRaises(SchemaError):
                unflatten_nodes(fields)

    def test_infer_records_merges_nested_and_null_values(self) -> None:
        root = infer_records(sample_records() + [{"id": None, "steps": [], "meta": "text"}])
        flat = flatten_nodes(root)
        self.assertEqual(flat["id"], "string")
        self.assertEqual(format_type(infer_records([{"id": None}]).children["id"]), "null")
        self.assertEqual(flat["steps"], "list<struct>")
        self.assertEqual(flat["steps[].tool_call.args_len"], "int")
        self.assertEqual(flat["meta"], "string | struct")
        self.assertEqual(flat["extra"], "float")
        self.assertEqual(format_type(root), "struct")
        self.assertIn("extra", flatten_nodes(infer_records(sample_records())))

    def test_infer_records_rejects_non_objects(self) -> None:
        with self.assertRaises(InventoryError):
            infer_records([["not", "an", "object"]])
        with self.assertRaises(InventoryError):
            infer_records([1])

    def test_compatibility_rules(self) -> None:
        self.assertTrue(is_compatible(parse_type("json"), parse_type("list<struct> | string")))
        self.assertTrue(is_compatible(parse_type("float"), parse_type("int | float")))
        self.assertFalse(is_compatible(parse_type("int"), parse_type("float")))
        self.assertFalse(is_compatible(parse_type("string"), parse_type("list<struct>")))
        self.assertTrue(is_compatible(parse_type("list<struct>"), parse_type("list<unknown>")))
        self.assertTrue(is_compatible(parse_type("string"), parse_type("null")))
        self.assertTrue(is_compatible(parse_type("bool"), parse_type("bool")))
        self.assertFalse(is_compatible(parse_type("bool"), parse_type("int")))


class DiffTests(unittest.TestCase):
    def test_reports_added_missing_and_type_changes(self) -> None:
        declared = declaration_schema(
            [
                {"name": "id", "dtype": "string"},
                {"name": "prompt", "dtype": "string"},
                {
                    "name": "steps",
                    "list": [{"name": "n", "dtype": "int64"}, {"name": "note", "dtype": "string"}],
                },
            ]
        )
        observed = declaration_schema(
            [
                {"name": "id", "dtype": "string"},
                {"name": "legacy", "dtype": "string"},
                {
                    "name": "steps",
                    "list": [{"name": "n", "dtype": "string"}],
                },
            ]
        )
        findings = diff_schemas(declared, observed, scope="card", readme_label="README.md")
        by_key = {(finding["code"], finding["path"]): finding for finding in findings}
        self.assertIn(("field_added", "prompt"), by_key)
        self.assertIn(("field_missing", "legacy"), by_key)
        self.assertIn(("field_type_changed", "steps[].n"), by_key)
        self.assertIn(("field_added", "steps[].note"), by_key)
        type_finding = by_key[("field_type_changed", "steps[].n")]
        self.assertEqual(type_finding["expected"], "int")
        self.assertEqual(type_finding["actual"], "string")
        self.assertIn("README.md", type_finding["message"])

    def test_json_declaration_ignores_observed_keys_and_type_union(self) -> None:
        declared = declaration_schema([{"name": "meta", "dtype": "json"}])
        observed = infer_records([{"meta": {"a": 1}}, {"meta": "text"}])
        self.assertEqual(diff_schemas(declared, observed, scope="release"), [])

    def test_release_type_change_records_offending_files(self) -> None:
        declared = declaration_schema([{"name": "messages", "dtype": "string"}])
        per_file = {
            "data/raw/batch-r01.jsonl": infer_records([{"messages": "ok"}]),
            "data/raw/batch-r02.jsonl": infer_records([{"messages": [{"role": "user"}]}]),
        }
        observed = infer_records([{"messages": "ok"}, {"messages": [{"role": "user"}]}])
        findings = diff_schemas(
            declared,
            observed,
            scope="release",
            per_file_nodes={path: nodes_by_path(root) for path, root in per_file.items()},
        )
        self.assertEqual(len(findings), 1)
        finding = findings[0]
        self.assertEqual(finding["code"], "field_type_changed")
        self.assertEqual(finding["expected"], "string")
        self.assertEqual(finding["actual"], "list<struct> | string")
        self.assertEqual(finding["files"], {"data/raw/batch-r02.jsonl": "list<struct>"})

    def test_nodes_by_path(self) -> None:
        root = infer_records(sample_records())
        mapping = nodes_by_path(root)
        self.assertEqual(format_type(mapping["steps[].tool_call.args_len"]), "int")


if __name__ == "__main__":
    unittest.main()
