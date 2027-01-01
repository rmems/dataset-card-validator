import json
import os
import subprocess
import sysconfig
import tempfile
import unittest
from pathlib import Path

from dataset_card_validator import CardError, markdown, metadata_yaml, validate

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CARD = EXAMPLES / "night-shift.json"
FILES = EXAMPLES / "inventory.txt"
CLI = Path(sysconfig.get_path("scripts")) / "dataset-card-validator"


class Cards(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "sample.json"
        self.base = {
            "version": 1,
            "dataset": "sample",
            "note": "Test.",
            "features": [{"name": "tags", "list": "string"}],
        }
        self.files = ["data/raw/batch-a.jsonl"]

    def check(self, **changes):
        self.path.write_text(json.dumps(self.base | changes), encoding="utf-8")
        return validate(self.path, self.files)

    def cli(self, *args):
        return subprocess.run(
            [str(CLI), *args], cwd=self.path.parent, capture_output=True, check=False
        )

    def test_installed_command(self):
        expected = CARD.with_suffix(".md").read_text(encoding="utf-8")
        yaml = expected.split("---\n", 2)[1]
        for mode, output in [("check", ""), ("yaml", yaml), ("markdown", expected)]:
            result = self.cli(CARD, FILES, "--format", mode)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, output.encode())
            self.assertEqual(result.stderr, b"")

    def test_cli_failure(self):
        self.path.write_text(CARD.read_text(encoding="utf-8"), encoding="utf-8")
        before = self.path.read_bytes()
        result = self.cli(self.path, FILES, "--format", "markdown")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"$.dataset", result.stderr)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.cli(CARD, self.path.parent / "absent").returncode, 2)

    def test_disclosures(self):
        self.files = []
        card = self.check(
            features=[],
            disclosures=["Short.", {"summary": "Long.", "ids": ["x"], "issues": [4]}],
        )
        self.assertEqual(metadata_yaml(card), "")
        self.assertTrue(markdown(card).startswith("# sample"))
        self.assertIn("IDs: x", markdown(card))
        self.assertIn("#4", markdown(card))
        del self.base["features"]
        self.assertEqual(metadata_yaml(self.check()), "")

    def test_invalid_values(self):
        for key, value in [
            ("version", True),
            ("dataset", "Sample"),
            ("config_name", "bad name"),
            ("split", ["train"]),
            ("split", "dev/test"),
            ("split", "dev-test"),
            ("note", "\ud800"),
            ("disclosures", [{"summary": "ok", "ids": ["\udfff"]}]),
            ("issues", [False]),
            ("disclosures", [{"summary": "ok", "ids": [" "]}]),
            ("note", " "),
            ("typo", 0),
        ]:
            with self.subTest(key=key), self.assertRaises(CardError) as error:
                self.check(**{key: value})
            self.assertIn("$." + key, str(error.exception))

    def test_features(self):
        for bad in [
            {"name": "2x", "dtype": "bool"},
            {"dtype": "date"},
            {"dtype": []},
            {"list": "invalid"},
            {"struct": []},
            {"list": []},
            {"dtype": "json", "optional": 1},
            {"dtype": "bool", "note": ""},
            {"list": "int32", "struct": []},
            {},
        ]:
            with self.subTest(bad=bad), self.assertRaises(CardError) as error:
                self.check(features=[{"name": "turns", "list": [{"name": "x"} | bad]}])
            self.assertIn("$.features[0].list[0]", str(error.exception))

    def test_duplicate_fields(self):
        with self.assertRaisesRegex(CardError, "duplicate field"):
            self.check(features=self.base["features"] * 2)
        with self.assertRaises(CardError) as error:
            self.check(features=[{"name": "row", "struct": self.base["features"] * 2}])
        self.assertIn("$.features[0].struct[1].name", str(error.exception))
        self.path.write_text('{"version":1,"version":1}', encoding="utf-8")
        with self.assertRaisesRegex(CardError, "duplicate JSON key"):
            validate(self.path, [])

    def test_patterns(self):
        for bad in [
            [],
            ["data/raw/*"] * 2,
            "data/raw/a**",
            "../*",
            "data/raw/../*",
            "data/raw//x",
            "data/raw/[ab]",
            "data/raw/./x",
            "/data/raw/*",
        ]:
            with self.subTest(bad=bad), self.assertRaisesRegex(CardError, "data_files"):
                self.check(data_files=bad)

    def test_coverage(self):
        self.files.append("data/raw/sub/batch-b.jsonl")
        with self.assertRaises(CardError) as error:
            self.check(data_files=["data/raw/*.jsonl", "data/raw/missing.jsonl"])
        self.assertIn("inventory[1]", str(error.exception))
        self.assertIn("$.data_files[1]", str(error.exception))
        with self.assertRaisesRegex(CardError, "multiple patterns"):
            self.check(data_files=["data/raw/**/batch-?.jsonl", "data/raw/*.jsonl"])
        card = self.check(
            config_name="on",
            split="no",
            data_files=["data/raw/sub/batch-?.jsonl", "data/raw/*.jsonl"],
        )
        yaml = metadata_yaml(card)
        self.assertIn('dataset_info:\n  - config_name: "on"', yaml)
        self.assertIn('split: "no"', yaml)
        self.assertIn('path: ["data/raw/sub/batch-?.jsonl", "data/raw/*.jsonl"]', yaml)
        self.files = []
        with self.assertRaisesRegex(CardError, "no file matches"):
            self.check()

    def test_inventory_paths(self):
        for name in [
            r"data/raw/batch-\a.jsonl",
            "data/raw/batch-\0.jsonl",
            "../outside",
            "/data/raw/file",
            "data/raw/../file",
            "data/raw//file",
        ]:
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(CardError, r"inventory\[0\]: expected"),
            ):
                self.files = [name]
                self.check()
        for value in [None, 1, "data/raw/a"]:
            with self.assertRaisesRegex(CardError, "iterable of paths"):
                self.files = value
                self.check()

    def test_recursive_glob(self):
        self.files.extend(
            ["data/raw/sub/batch-b.jsonl", "data/raw/sub/deep/batch-c.jsonl"]
        )
        self.check(data_files="data/raw/**/batch-?.jsonl")

    def test_explicit_basenames(self):
        for name in (
            "README.md",
            "config.json",
            "dataset_info.json",
            "dataset_infos.json",
            "dummy_data.zip",
            "dataset_dict.json",
        ):
            with self.subTest(name=name):
                self.files = ["data/raw/sub/" + name]
                with self.assertRaisesRegex(CardError, "no pattern covers"):
                    self.check(data_files="data/raw/**/*")
                self.check(data_files="data/raw/**/" + name)
        self.files = ["data/raw/config.json", "data/raw/Config.json"]
        self.check(data_files=["data/raw/*.json", "data/raw/config.json"])

    def test_reserved_split(self):
        with self.assertRaisesRegex(CardError, r"\$\.split: 'all' is reserved"):
            self.check(split="all")
        self.check(split="all2", config_name="all")

    def test_hidden_files(self):
        for suffix in [".archive/batch.jsonl", ".batch.jsonl", "__temp/a.jsonl"]:
            self.files = ["data/raw/" + suffix]
            with self.assertRaisesRegex(CardError, "no pattern covers"):
                self.check(data_files="data/raw/**/*.jsonl")
            self.check(data_files=self.files)
        self.files = ["data/raw/.archive/batch.jsonl"]
        self.check(data_files="data/raw/.*/batch.jsonl")

    def test_nested_limit(self):
        fields = self.base["features"]
        for _ in range(63):
            fields = [{"name": "x", "struct": fields}]
        self.assertIn("tags", markdown(self.check(features=fields)))
        with self.assertRaisesRegex(CardError, "nesting exceeds"):
            self.check(features=[{"name": "x", "list": fields}])
        result = self.cli(self.path, FILES, "--format", "markdown")
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"$.features", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_literal_annotations(self):
        card = self.check(
            note="1. Heading",
            disclosures=[{"summary": "---", "ids": ["_sample_", "a|b"]}],
        )
        output = markdown(card)
        self.assertIn(r"1\. Heading", output)
        self.assertIn(r"- \-\-\-", output)
        self.assertIn(r"IDs: \_sample\_, a&#124;b", output)

    def test_closed_reader(self):
        read_fd, write_fd = os.pipe()
        os.close(read_fd)
        with os.fdopen(write_fd, "wb") as writer:
            result = subprocess.run(
                [str(CLI), CARD, FILES, "--format", "markdown"],
                stdout=writer,
                stderr=subprocess.PIPE,
                check=False,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)

    def test_multi_split_paths(self):
        self.files = [
            "datasets/pilot/train.jsonl",
            "datasets/pilot/validation.jsonl",
        ]
        card = self.check(
            profile="portable",
            config_name="pilot",
            issues=[8],
            issues_url="https://github.com/rmems/synthetic-tutor/issues",
            splits={
                "train": "datasets/pilot/train.jsonl",
                "validation": "datasets/pilot/validation.jsonl",
            },
        )
        yaml = metadata_yaml(card)
        self.assertIn(
            "data_files:\n"
            '      - split: "train"\n'
            '        path: "datasets/pilot/train.jsonl"\n'
            '      - split: "validation"\n'
            '        path: "datasets/pilot/validation.jsonl"\n',
            yaml,
        )
        self.assertIn('dataset_info:\n  - config_name: "pilot"', yaml)
        self.assertIn(
            "Tracking issues: [#8](https://github.com/rmems/synthetic-tutor/issues/8)",
            markdown(card),
        )

    def test_factory_issue_links(self):
        card = self.check(issues=[4], disclosures=[{"summary": "ok", "issues": [9]}])
        output = markdown(card)
        self.assertIn(
            "[#4](https://github.com/rmems/synthetic-factory/issues/4)", output
        )
        self.assertIn(
            "[#9](https://github.com/rmems/synthetic-factory/issues/9)", output
        )

    def test_issue_links(self):
        for good in [
            "https://github.com/rmems/synthetic-tutor/issues",
            "https://example.invalid:8443/tracker/issues",
            "https://example.invalid/a%20b/issues",
        ]:
            with self.subTest(good=good):
                self.assertEqual(self.check(issues_url=good)["issues_url"], good)
        for bad in [
            "http://example.invalid/issues",
            "https://example.invalid/issues/",
            "https://example.invalid/issues?x=1",
            "https://example.invalid/issues#frag",
            "https://",
            "javascript:alert(1)",
            None,
            4,
            "",
        ]:
            with self.subTest(bad=bad), self.assertRaises(CardError) as error:
                self.check(issues_url=bad)
            self.assertIn("$.issues_url", str(error.exception))

    def test_portable_paths(self):
        with self.assertRaisesRegex(CardError, "data/raw/"):
            self.check(data_files="exports/train.jsonl")
        self.files = ["exports/train.jsonl"]
        with self.assertRaisesRegex(CardError, r"inventory\[0\]: expected"):
            self.check()
        card = self.check(profile="portable", data_files="exports/train.jsonl")
        self.assertIn('path: "exports/train.jsonl"', metadata_yaml(card))
        for bad in [
            "/exports/train.jsonl",
            "../exports/train.jsonl",
            "exports/../train.jsonl",
            "exports//train.jsonl",
            "exports/./train.jsonl",
            r"exports\train.jsonl",
            "exports/train.jsonl/",
            "exports/[ab].jsonl",
            "exports/a**.jsonl",
        ]:
            with self.subTest(bad=bad), self.assertRaisesRegex(CardError, "data_files"):
                self.check(profile="portable", data_files=bad)
        with self.assertRaisesRegex(CardError, "data_files"):
            self.check(profile="portable")
        for bad in [
            "/exports/train.jsonl",
            "../exports/train.jsonl",
            "exports/../train.jsonl",
            "exports//train.jsonl",
            "exports/./train.jsonl",
            r"exports\train.jsonl",
        ]:
            with self.subTest(bad=bad):
                self.files = [bad]
                with self.assertRaisesRegex(CardError, r"inventory\[0\]: expected"):
                    self.check(profile="portable", data_files="exports/*.jsonl")

    def test_split_rules(self):
        self.files = [
            "datasets/pilot/train.jsonl",
            "datasets/pilot/validation.jsonl",
        ]
        with self.assertRaisesRegex(CardError, r"\$\.splits"):
            self.check(
                profile="portable",
                splits={"train": "datasets/pilot/train.jsonl"},
                data_files="datasets/pilot/validation.jsonl",
            )
        with self.assertRaisesRegex(CardError, r"\$\.splits: expected"):
            self.check(profile="portable", splits={})
        for name in ["all", "Validation", "valid ation"]:
            with self.subTest(name=name), self.assertRaises(CardError) as error:
                self.check(
                    profile="portable",
                    splits={name: "datasets/pilot/train.jsonl"},
                )
            self.assertIn(f"$.splits.{name}", str(error.exception))
        with self.assertRaisesRegex(CardError, "duplicate pattern"):
            self.check(
                profile="portable",
                splits={
                    "train": "datasets/pilot/*.jsonl",
                    "validation": "datasets/pilot/*.jsonl",
                },
            )
        with self.assertRaisesRegex(CardError, "multiple splits cover"):
            self.check(
                profile="portable",
                splits={
                    "train": "datasets/pilot/train.jsonl",
                    "validation": "datasets/pilot/*.jsonl",
                },
            )

    def test_new_shard_not_omitted(self):
        self.files = [
            "datasets/pilot/train.jsonl",
            "datasets/pilot/validation.jsonl",
            "datasets/pilot/test.jsonl",
        ]
        with self.assertRaisesRegex(CardError, "no pattern covers"):
            self.check(
                profile="portable",
                splits={
                    "train": "datasets/pilot/train.jsonl",
                    "validation": "datasets/pilot/validation.jsonl",
                },
            )
        self.files = ["datasets/pilot/train.jsonl"]
        with self.assertRaisesRegex(CardError, "no file matches"):
            self.check(
                profile="portable",
                splits={
                    "train": "datasets/pilot/train.jsonl",
                    "validation": "datasets/pilot/validation.jsonl",
                },
            )
        self.files = [
            "datasets/pilot/train-01.jsonl",
            "datasets/pilot/train-02.jsonl",
        ]
        self.check(
            profile="portable",
            splits={"train": "datasets/pilot/train-*.jsonl"},
        )
        self.files.append("datasets/pilot/extra-03.jsonl")
        with self.assertRaisesRegex(CardError, "no pattern covers"):
            self.check(
                profile="portable",
                splits={"train": "datasets/pilot/train-*.jsonl"},
            )

    def test_profiles(self):
        with self.assertRaisesRegex(CardError, r"\$\.profile"):
            self.check(profile="custom")
        card = self.check(splits={"train": "data/raw/batch-*.jsonl"})
        self.assertIn('split: "train"', metadata_yaml(card))
        with self.assertRaisesRegex(CardError, "duplicate pattern"):
            self.check(
                splits={"train": ["data/raw/batch-*.jsonl", "data/raw/batch-*.jsonl"]}
            )

    def test_synthetic_tutor_example(self):
        declaration = EXAMPLES / "synthetic-tutor.json"
        files = EXAMPLES / "synthetic-tutor-inventory.txt"
        expected = declaration.with_suffix(".md").read_text(encoding="utf-8")
        yaml = expected.split("---\n", 2)[1]
        for mode, output in [("check", ""), ("yaml", yaml), ("markdown", expected)]:
            result = self.cli(declaration, files, "--format", mode)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, output.encode())
            self.assertEqual(result.stderr, b"")
        card = validate(declaration, files.read_text(encoding="utf-8").splitlines())
        self.assertEqual(
            [entry["split"] for entry in card["splits"]], ["train", "validation"]
        )
