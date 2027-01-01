"""Render normalized declarations in declaration order."""

import json
import re
from html import escape


def _yaml_fields(fields, indent):
    pad = " " * indent
    for field in fields:
        yield f"{pad}- name: {json.dumps(field['name'])}"
        for key in ("dtype", "list", "struct"):
            if key in field:
                value = field[key]
                if isinstance(value, list):
                    yield f"{pad}  {key}:"
                    yield from _yaml_fields(value, indent + 4)
                else:
                    yield f"{pad}  {key}: {json.dumps(value)}"


def metadata_yaml(card: dict) -> str:
    """Emit viewer metadata without front matter delimiters or card annotations."""
    if not card["features"]:
        return ""
    config = json.dumps(card["config_name"])
    lines = ["configs:", f"  - config_name: {config}", "    data_files:"]
    for entry in card["splits"]:
        paths = entry["data_files"]
        pattern = paths[0] if len(paths) == 1 else paths
        lines.append(f"      - split: {json.dumps(entry['split'])}")
        lines.append(f"        path: {json.dumps(pattern)}")
    lines.append("dataset_info:")
    if card["config_name"] == "default":
        lines.append("  features:")
        indent = 4
    else:
        lines.extend([f"  - config_name: {config}", "    features:"])
        indent = 6
    lines.extend(_yaml_fields(card["features"], indent))
    return "\n".join(lines) + "\n"


def _inline(value):
    text = escape(" ".join(value.splitlines()), quote=False)
    # Keep annotations literal even at the start of a paragraph or list item.
    text = re.sub(r"([\\`*_{}\[\]#~!+=-])", r"\\\1", text)
    text = text.replace("|", "&#124;")
    return re.sub(r"^(\d+)([.)])", r"\1\\\2", text)


def _rows(fields, prefix=""):
    for field in fields:
        path = prefix + field["name"]
        kind = next(k for k in ("dtype", "list", "struct") if k in field)
        value = field[kind]
        label = "struct" if isinstance(value, list) else value
        if kind == "list":
            label = f"list of {label}"
        optional = "yes" if field.get("optional") else ""
        note = _inline(field.get("note", ""))
        yield f"| `{path}` | {label} | {optional} | {note} |"
        if isinstance(value, list):
            yield from _rows(value, path + ("[]." if kind == "list" else "."))


def _refs(numbers, issues_url):
    if issues_url is None:
        return ", ".join(f"#{n}" for n in numbers)
    return ", ".join(f"[#{n}]({issues_url}/{n})" for n in numbers)


def markdown(card: dict) -> str:
    """Render the full card, omitting front matter for disclosure-only declarations."""
    yaml = metadata_yaml(card)
    issues_url = card["issues_url"]
    lines = ["---", yaml.rstrip(), "---", ""] if yaml else []
    lines.extend(["# " + card["dataset"], "", _inline(card["note"])])
    if card["issues"]:
        lines.extend(["", "Tracking issues: " + _refs(card["issues"], issues_url)])
    if card["features"]:
        lines.extend(
            [
                "",
                "## Fields",
                "",
                "| Field | Type | Optional | Note |",
                "| --- | --- | --- | --- |",
                *_rows(card["features"]),
            ]
        )
    if card["disclosures"]:
        lines.extend(["", "## Disclosures", ""])
        for item in card["disclosures"]:
            lines.append("- " + _inline(item["summary"]))
            if item["ids"]:
                lines.append("  - IDs: " + ", ".join(map(_inline, item["ids"])))
            if item["issues"]:
                lines.append("  - Issues: " + _refs(item["issues"], issues_url))
    return "\n".join(lines) + "\n"
