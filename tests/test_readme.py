from __future__ import annotations

import unittest

from dataset_card_validator.declaration import body_section, load_declaration, metadata_yaml
from dataset_card_validator.errors import CardFormatError
from dataset_card_validator.readme import (
    GENERATED_END_MD,
    GENERATED_END_YAML,
    GENERATED_START_MD,
    GENERATED_START_YAML,
    apply_declaration,
    readme_schema,
    render_readme,
)
from dataset_card_validator.schema import declaration_schema, diff_schemas, flatten_nodes
from tests.helpers import clone, passing_paths


class ReadmeUpdateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.declaration = load_declaration(passing_paths()["declaration"])
        self.readme = passing_paths()["readme"].read_text(encoding="utf-8")

    def test_passing_readme_is_byte_identical_after_apply(self) -> None:
        self.assertEqual(apply_declaration(self.readme, self.declaration), self.readme)
        self.assertEqual(apply_declaration(self.readme, self.declaration), self.readme)

    def test_preserves_user_markdown_before_and_after_generated_section(self) -> None:
        updated_declaration = clone(self.declaration)
        updated_declaration["features"].append({"name": "language", "dtype": "string"})
        updated_declaration["note"] = "Updated declaration note."
        updated = apply_declaration(self.readme, updated_declaration)
        self.assertIn("# Synthetic Tutor Dialogues", updated)
        self.assertIn("Tutor-training experiments only.", updated)
        self.assertIn("## License\n\nApache License 2.0. The fixture records are original", updated)
        self.assertIn("Updated declaration note.", updated)
        self.assertIn("- name: language", updated)
        start = updated.index(GENERATED_START_MD)
        end = updated.index(GENERATED_END_MD)
        self.assertLess(start, end)
        self.assertLess(end, updated.index("## License"))
        self.assertEqual(apply_declaration(updated, updated_declaration), updated)

    def test_fallback_without_markers_preserves_user_sections_and_front_matter(self) -> None:
        old_declaration = clone(self.declaration)
        old_declaration["features"] = [{"name": "id", "dtype": "string"}]
        old_readme = render_readme(
            old_declaration,
            "---\nlicense: apache-2.0\n---\n\n# My card\n\nUser intro paragraph.\n",
        )
        # Simulate an existing card written by an older producer without markers.
        unmarked = "\n".join(
            line
            for line in old_readme.split("\n")
            if not line.startswith(
                (GENERATED_START_YAML, GENERATED_END_YAML, GENERATED_START_MD, GENERATED_END_MD)
            )
        )
        unmarked = unmarked.replace(
            "## Dataset viewer schema",
            "## Dataset viewer schema\n\nOld generated body.",
        )
        unmarked += "\n## One more user section\n\nKeep this paragraph.\n"
        updated = apply_declaration(unmarked, self.declaration)
        self.assertIn("license: apache-2.0", updated)
        self.assertIn("# My card", updated)
        self.assertIn("User intro paragraph.", updated)
        self.assertIn("## One more user section", updated)
        self.assertIn("Keep this paragraph.", updated)
        self.assertNotIn("Old generated body.", updated)
        self.assertIn(GENERATED_START_YAML, updated)
        self.assertIn(GENERATED_START_MD, updated)
        self.assertIn("dataset_info:", updated)
        self.assertIn("| `tags` | optional |", updated)

    def test_unbalanced_markers_raise(self) -> None:
        broken = "---\n" + GENERATED_START_YAML + "\n---\n\n# Card\n"
        with self.assertRaises(CardFormatError):
            apply_declaration(broken, self.declaration)
        broken_body = "# Card\n\n" + GENERATED_START_MD + "\nold\n"
        with self.assertRaises(CardFormatError):
            apply_declaration(broken_body, self.declaration)

    def test_readme_schema_round_trip(self) -> None:
        declaration = self.declaration
        rebuilt = readme_schema(self.readme, declaration["config_name"])
        expected = declaration_schema(declaration["features"])
        self.assertEqual(flatten_nodes(rebuilt), flatten_nodes(expected))
        self.assertEqual(diff_schemas(expected, rebuilt, scope="card"), [])
        self.assertEqual(diff_schemas(rebuilt, expected, scope="release"), [])

    def test_named_config_round_trip(self) -> None:
        declaration = clone(self.declaration)
        declaration["config_name"] = "dialogues"
        readme = render_readme(declaration, "# Named config card\n")
        self.assertIn("- config_name: dialogues", readme)
        rebuilt = readme_schema(readme, "dialogues")
        self.assertEqual(
            flatten_nodes(rebuilt), flatten_nodes(declaration_schema(declaration["features"]))
        )

    def test_readme_without_front_matter_has_empty_schema(self) -> None:
        self.assertEqual(flatten_nodes(readme_schema("# Plain README\n")), {})

    def test_render_empty_readme(self) -> None:
        readme = render_readme(self.declaration)
        self.assertTrue(readme.startswith("---\n" + GENERATED_START_YAML + "\n"))
        self.assertIn(body_section(self.declaration).splitlines()[0], readme)
        self.assertIn(metadata_yaml(self.declaration).splitlines()[0], readme)
        self.assertTrue(readme.endswith(GENERATED_END_MD + "\n"))
        self.assertEqual(apply_declaration(readme, self.declaration), readme)


if __name__ == "__main__":
    unittest.main()
