from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dataset_card_validator.cli import EXIT_DRIFT, EXIT_INPUT_ERROR, EXIT_OK, main
from tests.helpers import PASSING, ROOT, failing_paths, passing_paths
from tests.test_drift import expected_failing_report


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + existing if existing else "")
    return subprocess.run(
        [sys.executable, "-m", "dataset_card_validator", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


class CliCheckTests(unittest.TestCase):
    def test_passing_example_exit_0(self) -> None:
        paths = passing_paths()
        result = run_cli(
            "check",
            "--declaration",
            str(paths["declaration"]),
            "--readme",
            str(paths["readme"]),
            "--inventory",
            str(paths["inventory"]),
        )
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertIn("no schema drift found", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_failing_example_exit_1_text_and_json(self) -> None:
        paths = failing_paths()
        base = [
            "check",
            "--declaration",
            str(paths["declaration"]),
            "--readme",
            str(paths["readme"]),
            "--inventory",
            str(paths["inventory"]),
        ]
        text_result = run_cli(*base)
        self.assertEqual(text_result.returncode, EXIT_DRIFT)
        self.assertIn("7 drift finding(s)", text_result.stdout)
        self.assertIn("[release] field_type_changed", text_result.stdout)
        json_result = run_cli(*base, "--format", "json")
        self.assertEqual(json_result.returncode, EXIT_DRIFT)
        self.assertEqual(json.loads(json_result.stdout), expected_failing_report())
        self.assertEqual(
            json_result.stdout,
            json.dumps(expected_failing_report(), indent=2, sort_keys=True) + "\n",
        )

    def test_output_file_matches_stdout_json(self) -> None:
        paths = failing_paths()
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "report.json"
            result = run_cli(
                "check",
                "--declaration",
                str(paths["declaration"]),
                "--readme",
                str(paths["readme"]),
                "--inventory",
                str(paths["inventory"]),
                "--format",
                "json",
                "--output",
                str(report_path),
            )
            self.assertEqual(result.returncode, EXIT_DRIFT)
            self.assertEqual(result.stdout, "")
            self.assertEqual(
                report_path.read_text(encoding="utf-8"),
                json.dumps(expected_failing_report(), indent=2, sort_keys=True) + "\n",
            )

    def test_identical_inputs_produce_identical_reports(self) -> None:
        paths = passing_paths()
        args = [
            "check",
            "--declaration",
            str(paths["declaration"]),
            "--readme",
            str(paths["readme"]),
            "--inventory",
            str(paths["inventory"]),
            "--format",
            "json",
        ]
        first = run_cli(*args)
        second = run_cli(*args)
        self.assertEqual(first.returncode, 0)
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(paths["readme"].read_bytes(), passing_paths()["readme"].read_bytes())


class CliRenderTests(unittest.TestCase):
    def test_check_then_render_preserves_user_markdown(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            readme = Path(tmp) / "README.md"
            shutil.copyfile(failing_paths()["readme"], readme)
            original = readme.read_text(encoding="utf-8")
            declaration = failing_paths()["declaration"]

            check = run_cli(
                "render", "--declaration", str(declaration), "--readme", str(readme), "--check"
            )
            self.assertEqual(check.returncode, EXIT_DRIFT)
            self.assertIn("out of date", check.stdout)
            self.assertEqual(readme.read_text(encoding="utf-8"), original)

            update = run_cli("render", "--declaration", str(declaration), "--readme", str(readme))
            self.assertEqual(update.returncode, EXIT_OK)
            self.assertIn("updated", update.stdout)
            updated = readme.read_text(encoding="utf-8")
            self.assertIn(
                "## License\n\nApache License 2.0. The fixture records are original", updated
            )
            self.assertIn("Offline validation examples only.", updated)
            self.assertIn("- name: language", updated)
            self.assertNotEqual(updated, original)

            recheck = run_cli(
                "render", "--declaration", str(declaration), "--readme", str(readme), "--check"
            )
            self.assertEqual(recheck.returncode, EXIT_OK)
            self.assertIn("up to date", recheck.stdout)

            rerender = run_cli("render", "--declaration", str(declaration), "--readme", str(readme))
            self.assertEqual(rerender.returncode, EXIT_OK)
            self.assertIn("unchanged", rerender.stdout)
            self.assertEqual(readme.read_text(encoding="utf-8"), updated)

    def test_render_check_on_passing_example_exit_0(self) -> None:
        paths = passing_paths()
        result = run_cli(
            "render",
            "--declaration",
            str(paths["declaration"]),
            "--readme",
            str(paths["readme"]),
            "--check",
        )
        self.assertEqual(result.returncode, EXIT_OK)
        self.assertIn("up to date", result.stdout)


class CliInventoryTests(unittest.TestCase):
    def test_inventory_command_writes_stable_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "inventory.json"
            result = run_cli(
                "inventory",
                "--root",
                str(PASSING),
                "--dataset",
                "tutor-dialogues",
                "--output",
                str(output),
            )
            self.assertEqual(result.returncode, EXIT_OK)
            self.assertIn("wrote 2 file(s)", result.stdout)
            self.assertEqual(
                output.read_text(encoding="utf-8"),
                passing_paths()["inventory"].read_text(encoding="utf-8"),
            )

    def test_inventory_command_respects_pattern_and_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "inventory.json"
            result = run_cli(
                "inventory",
                "--root",
                str(PASSING),
                "--dataset",
                "tutor-dialogues",
                "--split",
                "validation",
                "--pattern",
                "data/raw/train-r01.jsonl",
                "--output",
                str(output),
            )
            self.assertEqual(result.returncode, EXIT_OK)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(len(payload["files"]), 1)
            self.assertEqual(payload["files"][0]["path"], "data/raw/train-r01.jsonl")
            self.assertEqual(payload["files"][0]["split"], "validation")


class CliErrorTests(unittest.TestCase):
    def test_input_errors_exit_2(self) -> None:
        paths = passing_paths()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            malformed = tmp_dir / "tutor-dialogues.json"
            malformed.write_text("{bad json", encoding="utf-8")
            mismatched = tmp_dir / "inventory.json"
            payload = json.loads(paths["inventory"].read_text(encoding="utf-8"))
            payload["dataset"] = "other-dataset"
            mismatched.write_text(json.dumps(payload), encoding="utf-8")
            broken_readme = tmp_dir / "README.md"
            broken_readme.write_text(
                "# Card\n\n<!-- dataset-card:generated:start -->\nold\n", encoding="utf-8"
            )

            cases = [
                [
                    "check",
                    "--declaration",
                    str(paths["declaration"]),
                    "--readme",
                    str(tmp_dir / "missing.md"),
                    "--inventory",
                    str(paths["inventory"]),
                ],
                [
                    "check",
                    "--declaration",
                    str(tmp_dir / "missing.json"),
                    "--readme",
                    str(paths["readme"]),
                    "--inventory",
                    str(paths["inventory"]),
                ],
                [
                    "check",
                    "--declaration",
                    str(malformed),
                    "--readme",
                    str(paths["readme"]),
                    "--inventory",
                    str(paths["inventory"]),
                ],
                [
                    "check",
                    "--declaration",
                    str(paths["declaration"]),
                    "--readme",
                    str(paths["readme"]),
                    "--inventory",
                    str(mismatched),
                ],
                [
                    "render",
                    "--declaration",
                    str(paths["declaration"]),
                    "--readme",
                    str(broken_readme),
                ],
                [
                    "inventory",
                    "--root",
                    str(tmp_dir / "missing"),
                    "--dataset",
                    "tutor-dialogues",
                    "--output",
                    str(tmp_dir / "out.json"),
                ],
            ]
            for args in cases:
                with self.subTest(args=args[0:2]):
                    result = run_cli(*args)
                    self.assertEqual(result.returncode, EXIT_INPUT_ERROR, result.stderr)
                    self.assertIn("error:", result.stderr)

    def test_usage_error_exit_2(self) -> None:
        result = run_cli("check")
        self.assertEqual(result.returncode, EXIT_INPUT_ERROR)
        result = run_cli("unknown-command")
        self.assertEqual(result.returncode, EXIT_INPUT_ERROR)


class InProcessNoNetworkTests(unittest.TestCase):
    def test_main_runs_without_network(self) -> None:
        def forbidden(*args, **kwargs):
            raise AssertionError("network access attempted")

        paths = passing_paths()
        failing = failing_paths()
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            mock.patch.object(socket, "socket", side_effect=forbidden),
            mock.patch.object(socket, "create_connection", side_effect=forbidden),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = main(
                [
                    "check",
                    "--declaration",
                    str(paths["declaration"]),
                    "--readme",
                    str(paths["readme"]),
                    "--inventory",
                    str(paths["inventory"]),
                ]
            )
            failing_code = main(
                [
                    "check",
                    "--declaration",
                    str(failing["declaration"]),
                    "--readme",
                    str(failing["readme"]),
                    "--inventory",
                    str(failing["inventory"]),
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(failing_code, EXIT_DRIFT)
        self.assertEqual(stderr.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
