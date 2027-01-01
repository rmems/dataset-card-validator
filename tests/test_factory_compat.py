"""Compatibility checks against the pinned Factory declarations and renderer.

The fixtures under tests/fixtures/factory are local copies pinned from
rmems/synthetic-factory at the revision recorded in SOURCE.json. Factory
files are never modified. Every declaration is compared through its normalized
schema, YAML block and rendered Markdown facts.
"""

import hashlib
import html
import importlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

import dataset_card_validator
from dataset_card_validator import CardError, markdown, metadata_yaml, validate

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "factory"
SCHEMAS = FIXTURES / "card-schemas"
UPSTREAM = FIXTURES / "pipelines"
MANIFEST = FIXTURES / "SOURCE.json"
PINNED_REVISION = "94f7a20a1a437fe615a89a53b3aed39b3e8902cc"
DECLARATION_COUNT = 35
UPSTREAM_MODULES = (
    "card_schema.py",
    "card_schema_core.py",
    "card_schema_coverage.py",
    "card_schema_render.py",
    "card_schema_validate.py",
    "card_schema_yaml.py",
)
INVENTORY = (
    "data/raw/batch-r01.jsonl",
    "data/raw/batch-r02.jsonl",
    "data/raw/batch-r98.jsonl",
)
INVENTORY_ORDERS = (
    INVENTORY,
    tuple(reversed(INVENTORY)),
    (INVENTORY[1], INVENTORY[2], INVENTORY[0]),
    (INVENTORY[2], INVENTORY[0], INVENTORY[1]),
)
KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$")
TRACKED_RE = re.compile(
    r" Tracked in ((?:\[#\d+\]\([^)]+\))(?:, \[#\d+\]\([^)]+\))*)\.$"
)
CONFIG_RE = re.compile(
    r"^The `configs` / `dataset_info` metadata above declares config "
    r"`([^`]*)`, split `([^`]*)`, over (.*)\.$"
)


UPSTREAM_MODULE_NAMES = tuple(name.removesuffix(".py") for name in UPSTREAM_MODULES)


def load_upstream():
    """Import the pinned upstream card_schema copy without shared import state."""
    saved_modules = {
        name: sys.modules.pop(name, None) for name in UPSTREAM_MODULE_NAMES
    }
    saved_path = list(sys.path)
    try:
        sys.path.insert(0, str(UPSTREAM))
        card_schema = importlib.import_module("card_schema")
        module_path = Path(card_schema.__file__).resolve()
        if UPSTREAM.resolve() not in module_path.parents:
            raise AssertionError(f"imported a different card_schema from {module_path}")
        return card_schema
    finally:
        sys.path[:] = saved_path
        for name in UPSTREAM_MODULE_NAMES:
            if saved_modules.get(name) is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = saved_modules[name]


UPSTREAM_CARD_SCHEMA = load_upstream()


def deep_differences(expected, actual, path="$"):
    """Return field-level differences between two nested JSON-like values."""
    differences = []
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in sorted(set(expected) | set(actual)):
            child = f"{path}.{key}" if path != "$" else f"$.{key}"
            if key not in expected:
                differences.append(f"{child}: unexpected in local output")
            elif key not in actual:
                differences.append(f"{child}: missing from local output")
            else:
                differences.extend(deep_differences(expected[key], actual[key], child))
        return differences
    if isinstance(expected, list) and isinstance(actual, list):
        for index in range(max(len(expected), len(actual))):
            child = f"{path}[{index}]"
            if index >= len(expected):
                differences.append(f"{child}: unexpected in local output")
            elif index >= len(actual):
                differences.append(f"{child}: missing from local output")
            else:
                differences.extend(
                    deep_differences(expected[index], actual[index], child)
                )
        return differences
    if type(expected) is not type(actual) or expected != actual:
        differences.append(f"{path}: upstream {expected!r} != local {actual!r}")
    return differences


def _yaml_tokens(text):
    tokens = []
    for line in text.splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        if "\t" in line[:indent]:
            raise ValueError(f"tab indentation in YAML line {line!r}")
        tokens.append((indent, line[indent:]))
    return tokens


def _yaml_scalar(text):
    if text.startswith(('"', "[", "{")):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"unsupported YAML scalar {text!r}") from exc
    return text


def _parse_yaml_mapping(tokens, index, indent):
    result = {}
    while index < len(tokens):
        line_indent, text = tokens[index]
        if line_indent < indent:
            break
        if line_indent > indent:
            raise ValueError(f"unexpected YAML indentation for {text!r}")
        if text.startswith("- "):
            break
        match = KEY_RE.match(text)
        if match is None:
            raise ValueError(f"unsupported YAML line {text!r}")
        key, rest = match.group(1), match.group(2)
        index += 1
        if rest:
            result[key] = _yaml_scalar(rest)
            continue
        if index >= len(tokens):
            raise ValueError(f"missing YAML value for {key!r}")
        next_indent, next_text = tokens[index]
        if next_indent == indent and next_text.startswith("- "):
            result[key], index = _parse_yaml_sequence(tokens, index, next_indent)
        elif next_indent > indent:
            parser = (
                _parse_yaml_sequence
                if next_text.startswith("- ")
                else _parse_yaml_mapping
            )
            result[key], index = parser(tokens, index, next_indent)
        else:
            raise ValueError(f"missing nested YAML block for {key!r}")
    return result, index


def _parse_yaml_sequence(tokens, index, indent):
    result = []
    while index < len(tokens):
        line_indent, text = tokens[index]
        if line_indent != indent or not text.startswith("- "):
            break
        content = text[2:]
        index += 1
        if KEY_RE.match(content) is None:
            result.append(_yaml_scalar(content))
            continue
        nested = [(indent + 2, content)]
        while index < len(tokens) and tokens[index][0] > indent:
            nested.append(tokens[index])
            index += 1
        item, consumed = _parse_yaml_mapping(nested, 0, indent + 2)
        if consumed != len(nested):
            raise ValueError("unparsed YAML sequence item")
        result.append(item)
    return result, index


def parse_yaml_block(text):
    """Parse the restricted block-style YAML emitted by both renderers."""
    tokens = _yaml_tokens(text)
    if not tokens:
        return None
    if tokens[0][0] != 0:
        raise ValueError("expected a top-level YAML mapping")
    value, index = _parse_yaml_mapping(tokens, 0, 0)
    if index != len(tokens):
        raise ValueError(f"unparsed YAML content {tokens[index]!r}")
    return value


def unescape_inline(text):
    """Reverse the renderer's Markdown escaping for literal card text."""
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            out.append(text[index + 1])
            index += 2
            continue
        out.append(char)
        index += 1
    return html.unescape("".join(out))


def feature_rows(features, prefix=""):
    """Yield (path, rendered type label) in declaration order."""
    for feature in features:
        path = prefix + feature["name"]
        if "dtype" in feature:
            yield path, feature["dtype"]
        elif "struct" in feature:
            yield path, "struct"
        else:
            child = feature["list"]
            label = f"list of {child}" if isinstance(child, str) else "list of struct"
            yield path, label
        if "struct" in feature:
            yield from feature_rows(feature["struct"], path + ".")
        elif isinstance(feature.get("list"), list):
            yield from feature_rows(feature["list"], path + "[].")


def _table_cells(line):
    if not (line.startswith("| ") and line.endswith(" |")):
        raise ValueError(f"unexpected Markdown table row {line!r}")
    return [cell.strip() for cell in line[2:-2].split(" | ")]


def _split_tracked(text):
    match = TRACKED_RE.search(text)
    if match is None:
        return text, []
    issues = [int(number) for number in re.findall(r"\[#(\d+)\]", match.group(1))]
    return text[: match.start()], issues


def parse_local_markdown(text):
    """Extract the declaration facts rendered by dataset_card_validator."""
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end == -1:
            raise ValueError("local Markdown front matter is not closed")
        front_matter = text[4:end]
        body = text[end + 5 :]
    else:
        front_matter = ""
        body = text
    facts = {
        "front_matter": front_matter,
        "note": "",
        "issues": [],
        "fields": {},
        "field_order": [],
        "disclosures": [],
    }
    lines = body.splitlines()
    index = 0
    while index < len(lines) and lines[index] == "":
        index += 1
    if index >= len(lines) or not lines[index].startswith("# "):
        raise ValueError("local Markdown is missing the dataset title")
    index += 1
    while index < len(lines) and lines[index] == "":
        index += 1
    if index >= len(lines):
        raise ValueError("local Markdown is missing the note")
    facts["note"] = unescape_inline(lines[index])
    index += 1
    while index < len(lines) and lines[index] == "":
        index += 1
    if index < len(lines) and lines[index].startswith("Tracking issues: "):
        facts["issues"] = [
            int(number) for number in re.findall(r"#(\d+)", lines[index])
        ]
        index += 1
    while index < len(lines) and lines[index] == "":
        index += 1
    if index < len(lines) and lines[index] == "## Fields":
        index += 1
        while index < len(lines) and lines[index] == "":
            index += 1
        if index >= len(lines) or lines[index] != "| Field | Type | Optional | Note |":
            raise ValueError("local Markdown is missing the Fields table header")
        index += 2
        while index < len(lines) and lines[index]:
            cells = _table_cells(lines[index])
            index += 1
            if len(cells) != 4:
                raise ValueError(f"unexpected Fields row {cells!r}")
            raw_path, label, optional, raw_note = cells
            if not (raw_path.startswith("`") and raw_path.endswith("`")):
                raise ValueError(f"unexpected field path cell {raw_path!r}")
            path = raw_path[1:-1]
            facts["fields"][path] = {
                "type": label,
                "optional": optional == "yes",
                "note": unescape_inline(raw_note),
            }
            facts["field_order"].append(path)
    while index < len(lines) and lines[index] == "":
        index += 1
    if index < len(lines) and lines[index] == "## Disclosures":
        index += 1
        while index < len(lines):
            if lines[index] == "":
                index += 1
                continue
            if not lines[index].startswith("- "):
                raise ValueError(f"unexpected disclosure line {lines[index]!r}")
            item = {
                "summary": unescape_inline(lines[index][2:]),
                "ids": [],
                "issues": [],
            }
            index += 1
            while index < len(lines) and lines[index].startswith("  - "):
                detail = lines[index][4:]
                index += 1
                if detail.startswith("IDs: "):
                    item["ids"] = [
                        unescape_inline(value) for value in detail[5:].split(", ")
                    ]
                elif detail.startswith("Issues: "):
                    item["issues"] = [
                        int(number) for number in re.findall(r"#(\d+)", detail)
                    ]
                else:
                    raise ValueError(f"unexpected disclosure detail {detail!r}")
            facts["disclosures"].append(item)
    return facts


def parse_upstream_markdown(text):
    """Extract the declaration facts rendered by the upstream renderer."""
    lines = text.splitlines()
    if not lines or lines[0] != "## Dataset viewer schema":
        raise ValueError("upstream Markdown is missing the viewer schema heading")
    index = 1
    while index < len(lines) and lines[index] == "":
        index += 1
    if index >= len(lines):
        raise ValueError("upstream Markdown is missing the note")
    note, issues = _split_tracked(lines[index])
    facts = {
        "note": note,
        "issues": issues,
        "config_name": None,
        "split": None,
        "patterns": [],
        "json_columns": [],
        "field_notes": {},
        "disclosures": [],
    }
    index += 1
    while index < len(lines):
        line = lines[index]
        if line.startswith("The `configs` / `dataset_info` metadata above"):
            match = CONFIG_RE.match(line)
            if match is None:
                raise ValueError(f"unexpected config summary line {line!r}")
            facts["config_name"] = match.group(1)
            facts["split"] = match.group(2)
            facts["patterns"] = re.findall(r"`([^`]*)`", match.group(3))
            index += 1
        elif line.startswith("Columns declared as `json`"):
            _, _, listed = line.partition("Arrow cast error: ")
            if not listed:
                raise ValueError(f"unexpected json column line {line!r}")
            facts["json_columns"] = re.findall(r"`([^`]*)`", listed)
            index += 1
        elif line == "| Field | Status | Note |":
            index += 2
            while index < len(lines) and lines[index]:
                cells = _table_cells(lines[index])
                if len(cells) != 3:
                    raise ValueError(f"unexpected field note row {cells!r}")
                raw_path, status, raw_note = cells
                if status not in ("optional", "present on every record"):
                    raise ValueError(f"unexpected field status {status!r}")
                facts["field_notes"][raw_path.strip("`")] = {
                    "optional": status == "optional",
                    "note": "" if raw_note == "\u2014" else raw_note,
                }
                index += 1
        elif line == "### Known payload disclosures":
            index += 1
            while index < len(lines):
                if lines[index] == "":
                    index += 1
                    continue
                if not lines[index].startswith("- "):
                    raise ValueError(f"unexpected disclosure line {lines[index]!r}")
                summary, disclosure_issues = _split_tracked(lines[index][2:])
                index += 1
                ids = []
                if index < len(lines) and lines[index].startswith("  Record ids: "):
                    ids = re.findall(r"`([^`]*)`", lines[index])
                    index += 1
                facts["disclosures"].append(
                    {
                        "summary": summary,
                        "ids": ids,
                        "issues": disclosure_issues,
                    }
                )
        else:
            index += 1
    return facts


def markdown_differences(upstream, local, local_card):
    """Compare the declaration facts both Markdown renderers expose."""
    differences = []
    if upstream["note"] != local["note"]:
        differences.append(
            f"note: upstream markdown {upstream['note']!r} != local {local['note']!r}"
        )
    if upstream["issues"] != local["issues"]:
        differences.append(
            f"issues: upstream markdown {upstream['issues']!r} != local {local['issues']!r}"
        )
    if upstream["config_name"] is not None:
        for key in ("config_name", "split"):
            if upstream[key] != local_card[key]:
                differences.append(
                    f"{key}: upstream markdown {upstream[key]!r} != local schema "
                    f"{local_card[key]!r}"
                )
        if upstream["patterns"] != local_card["data_files"]:
            differences.append(
                f"data_files: upstream markdown {upstream['patterns']!r} "
                f"!= local schema {local_card['data_files']!r}"
            )
    expected_rows = list(feature_rows(local_card["features"]))
    expected_paths = [path for path, _ in expected_rows]
    for path, label in expected_rows:
        if path not in local["fields"]:
            differences.append(f"fields.{path}: missing from local Fields table")
        elif local["fields"][path]["type"] != label:
            differences.append(
                f"fields.{path}.type: expected {label!r} "
                f"!= local {local['fields'][path]['type']!r}"
            )
    for path in local["field_order"]:
        if path not in expected_paths:
            differences.append(f"fields.{path}: unexpected row in local Fields table")
    if local["field_order"] != expected_paths and set(local["field_order"]) == set(
        expected_paths
    ):
        differences.append(
            "fields: local Fields table order does not match declaration order"
        )
    local_json_columns = [
        path
        for path in local["field_order"]
        if local["fields"][path]["type"] in ("json", "list of json")
    ]
    if upstream["json_columns"] != local_json_columns:
        differences.append(
            "json columns: upstream markdown "
            f"{upstream['json_columns']!r} != local Fields table "
            f"{local_json_columns!r}"
        )
    for path, upstream_note in upstream["field_notes"].items():
        if path not in local["fields"]:
            differences.append(
                f"fields.{path}: upstream note row missing from local Fields table"
            )
            continue
        local_row = local["fields"][path]
        if upstream_note["optional"] != local_row["optional"]:
            differences.append(
                f"fields.{path}.optional: upstream markdown "
                f"{upstream_note['optional']!r} != local {local_row['optional']!r}"
            )
        if upstream_note["note"] != local_row["note"]:
            differences.append(
                f"fields.{path}.note: upstream markdown {upstream_note['note']!r} "
                f"!= local {local_row['note']!r}"
            )
    for path in local["field_order"]:
        row = local["fields"][path]
        if (row["optional"] or row["note"]) and path not in upstream["field_notes"]:
            differences.append(
                f"fields.{path}: local renders an annotation upstream markdown omits"
            )
    if len(upstream["disclosures"]) != len(local["disclosures"]):
        differences.append(
            "disclosures: upstream markdown has "
            f"{len(upstream['disclosures'])} items, local has "
            f"{len(local['disclosures'])}"
        )
    for index, (up_item, local_item) in enumerate(
        zip(upstream["disclosures"], local["disclosures"], strict=False)
    ):
        for key in ("summary", "ids", "issues"):
            if up_item[key] != local_item[key]:
                differences.append(
                    f"disclosures[{index}].{key}: upstream markdown "
                    f"{up_item[key]!r} != local {local_item[key]!r}"
                )
    return differences


def compare_declaration(path, upstream_module):
    """Return all differences between upstream and local outputs for one file."""
    name = path.stem
    payload = json.loads(path.read_text(encoding="utf-8"))
    upstream_declaration = upstream_module.validate(payload, name)
    local_declaration = validate(path, INVENTORY)
    differences = [
        f"normalized {difference}"
        for difference in deep_differences(upstream_declaration, local_declaration)
    ]
    upstream_yaml = upstream_module.metadata_yaml(upstream_declaration)
    local_yaml = metadata_yaml(local_declaration)
    try:
        upstream_yaml_data = parse_yaml_block(upstream_yaml)
        local_yaml_data = parse_yaml_block(local_yaml)
    except ValueError as exc:
        differences.append(f"yaml block parse error: {exc}")
    else:
        differences.extend(
            f"yaml block {difference}"
            for difference in deep_differences(upstream_yaml_data, local_yaml_data)
        )
    upstream_facts = parse_upstream_markdown(
        upstream_module.body_section(upstream_declaration)
    )
    local_facts = parse_local_markdown(markdown(local_declaration))
    if local_yaml:
        if local_facts["front_matter"] + "\n" != local_yaml:
            differences.append(
                "markdown front matter does not equal the rendered YAML block"
            )
    elif local_facts["front_matter"]:
        differences.append("markdown front matter is present without a YAML block")
    differences.extend(
        f"markdown {difference}"
        for difference in markdown_differences(
            upstream_facts, local_facts, local_declaration
        )
    )
    return differences


def payload_names(inventory):
    """Convert data/raw/ inventory paths to upstream payload names."""
    return [name.removeprefix("data/raw/") for name in inventory]


class FactoryCompatibility(unittest.TestCase):
    def test_fixture_manifest_matches_pinned_revision(self):
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(manifest["revision"], PINNED_REVISION)
        files = manifest["files"]
        self.assertEqual(len(files), DECLARATION_COUNT + len(UPSTREAM_MODULES))
        for relative, expected in files.items():
            path = FIXTURES / relative
            self.assertTrue(path.is_file(), relative)
            data = path.read_bytes()
            self.assertEqual(len(data), expected["bytes"], relative)
            self.assertEqual(
                hashlib.sha256(data).hexdigest(), expected["sha256"], relative
            )
        declarations = sorted(SCHEMAS.glob("*.json"))
        self.assertEqual(len(declarations), DECLARATION_COUNT)
        self.assertEqual(
            sorted(path.name for path in UPSTREAM.glob("*.py")),
            sorted(UPSTREAM_MODULES),
        )
        for path in declarations:
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["dataset"], path.stem, path.name)

    def test_pinned_declarations_match_upstream(self):
        failures = []
        for path in sorted(SCHEMAS.glob("*.json")):
            try:
                differences = compare_declaration(path, UPSTREAM_CARD_SCHEMA)
            except Exception as exc:  # noqa: BLE001 - report per file
                differences = [f"comparison raised {type(exc).__name__}: {exc}"]
            failures.extend(f"{path.name}: {difference}" for difference in differences)
        self.assertEqual(failures, [], "\n" + "\n".join(failures))

    def test_permuted_inventory_order_is_stable(self):
        failures = []
        for path in sorted(SCHEMAS.glob("*.json")):
            baseline = validate(path, INVENTORY_ORDERS[0])
            baseline_yaml = metadata_yaml(baseline)
            baseline_markdown = markdown(baseline)
            for order in INVENTORY_ORDERS[1:]:
                with self.subTest(dataset=path.stem, order=order):
                    card = validate(path, order)
                    if card != baseline:
                        failures.append(
                            f"{path.name}: normalized schema changed for {order!r}"
                        )
                    if metadata_yaml(card) != baseline_yaml:
                        failures.append(
                            f"{path.name}: YAML block changed for {order!r}"
                        )
                    if markdown(card) != baseline_markdown:
                        failures.append(f"{path.name}: Markdown changed for {order!r}")
        self.assertEqual(failures, [], "\n" + "\n".join(failures))

    def test_disclosure_only_declaration_matches_upstream(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "compat-fixture.json"
            payload = {
                "version": 1,
                "dataset": "compat-fixture",
                "note": "Disclosure only.",
                "features": [],
                "disclosures": [
                    "Short.",
                    {"summary": "Long.", "ids": ["x", "y"], "issues": [4]},
                ],
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(compare_declaration(path, UPSTREAM_CARD_SCHEMA), [])

    def test_upstream_loader_leaves_no_shared_import_state(self):
        self.assertNotIn(str(UPSTREAM), sys.path)
        leaked = [
            name
            for name, module in sys.modules.items()
            if getattr(module, "__file__", None)
            and UPSTREAM.resolve() in Path(module.__file__).resolve().parents
        ]
        self.assertEqual(leaked, [])

    def test_pinned_declarations_covered_in_both_checkers(self):
        failures = []
        for path in sorted(SCHEMAS.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            declaration = UPSTREAM_CARD_SCHEMA.validate(payload, path.stem)
            errors = UPSTREAM_CARD_SCHEMA.payload_coverage_errors(
                declaration, payload_names(INVENTORY)
            )
            if errors:
                failures.append(f"{path.name}: upstream coverage errors {errors!r}")
            card = validate(path, INVENTORY)
            if card != declaration:
                failures.append(
                    f"{path.name}: local normalized schema differs from upstream"
                )
        self.assertEqual(failures, [], "\n" + "\n".join(failures))


class CoverageParity(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.dataset = "compat-fixture"
        source = SCHEMAS / "long-horizon-coding-trajectories.json"
        self.base = json.loads(source.read_text(encoding="utf-8"))

    def write(self, **changes):
        payload = self.base | changes | {"dataset": self.dataset}
        path = self.root / f"{self.dataset}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path, payload

    def upstream_errors(self, payload, inventory):
        declaration = UPSTREAM_CARD_SCHEMA.validate(payload, self.dataset)
        return UPSTREAM_CARD_SCHEMA.payload_coverage_errors(
            declaration, payload_names(inventory)
        )

    def test_empty_patterns(self):
        for value in ([], ""):
            with self.subTest(value=value):
                path, payload = self.write(data_files=value)
                with self.assertRaises(CardError) as local_error:
                    validate(path, INVENTORY)
                with self.assertRaises(UPSTREAM_CARD_SCHEMA.CardSchemaError) as up:
                    UPSTREAM_CARD_SCHEMA.validate(payload, self.dataset)
                self.assertIn("data_files", str(local_error.exception))
                self.assertIn("data_files", str(up.exception))

    def test_unmatched_inventory_file(self):
        path, payload = self.write(data_files="data/raw/batch-*.jsonl")
        inventory = ["data/raw/batch-r01.jsonl", "data/raw/extra.jsonl"]
        with self.assertRaises(CardError) as local_error:
            validate(path, inventory)
        self.assertIn("inventory[1]", str(local_error.exception))
        self.assertIn("data/raw/extra.jsonl", str(local_error.exception))
        errors = self.upstream_errors(payload, inventory)
        self.assertEqual(len(errors), 1)
        self.assertIn("data/raw/extra.jsonl", errors[0])
        self.assertEqual(
            self.upstream_errors(payload, ["data/raw/batch-r01.jsonl"]), []
        )
        validate(path, ["data/raw/batch-r01.jsonl"])

    def test_unmatched_pattern(self):
        patterns = ["data/raw/batch-*.jsonl", "data/raw/missing-*.jsonl"]
        path, payload = self.write(data_files=patterns)
        inventory = ["data/raw/batch-r01.jsonl"]
        with self.assertRaises(CardError) as local_error:
            validate(path, inventory)
        self.assertIn("$.data_files[1]", str(local_error.exception))
        self.assertIn("data/raw/missing-*.jsonl", str(local_error.exception))
        errors = self.upstream_errors(payload, inventory)
        self.assertEqual(len(errors), 1)
        self.assertIn("data/raw/missing-*.jsonl", errors[0])

    def test_nested_file_not_covered_by_single_star(self):
        path, payload = self.write(data_files="data/raw/*.jsonl")
        inventory = [
            "data/raw/batch-r01.jsonl",
            "data/raw/nested/batch-r02.jsonl",
        ]
        with self.assertRaises(CardError) as local_error:
            validate(path, inventory)
        self.assertIn("data/raw/nested/batch-r02.jsonl", str(local_error.exception))
        errors = self.upstream_errors(payload, inventory)
        self.assertEqual(len(errors), 1)
        self.assertIn("data/raw/nested/batch-r02.jsonl", errors[0])

        nested_only = ["data/raw/nested/batch-r02.jsonl"]
        path, payload = self.write(data_files="data/raw/**/*.jsonl")
        validate(path, nested_only)
        self.assertEqual(self.upstream_errors(payload, nested_only), [])


class Packaging(unittest.TestCase):
    def test_fixture_contents_stay_out_of_installed_package(self):
        package_dir = Path(dataset_card_validator.__file__).resolve().parent
        self.assertNotIn(FIXTURES.resolve(), package_dir.parents)
        packaged = sorted(
            path.relative_to(package_dir).as_posix()
            for path in package_dir.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts
        )
        self.assertEqual(
            packaged, ["__init__.py", "cli.py", "render.py", "validation.py"]
        )
        packaged_names = {Path(relative).name for relative in packaged}
        fixture_names = {path.name for path in FIXTURES.rglob("*") if path.is_file()}
        self.assertFalse(packaged_names & fixture_names)


if __name__ == "__main__":
    unittest.main()
