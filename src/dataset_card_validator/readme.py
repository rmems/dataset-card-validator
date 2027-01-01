"""Read, compare, and update dataset card READMEs while preserving user prose."""

from __future__ import annotations

import re

from .declaration import body_section, metadata_yaml
from .errors import CardFormatError
from .schema import TypeNode, declaration_schema
from .yaml_subset import parse_yaml_lines

GENERATED_START_YAML = "# dataset-card:generated:start"
GENERATED_END_YAML = "# dataset-card:generated:end"
GENERATED_START_MD = "<!-- dataset-card:generated:start -->"
GENERATED_END_MD = "<!-- dataset-card:generated:end -->"
SCHEMA_HEADING = "## Dataset viewer schema"

_TOP_LEVEL_KEY_RE = re.compile(r"^([A-Za-z0-9_.-]+):")
_YAML_KEYS = frozenset({"configs", "dataset_info"})


def _split_lines(text: str) -> tuple[list[str], bool]:
    if text == "":
        return [], False
    trailing_newline = text.endswith("\n")
    lines = text.split("\n")
    if trailing_newline:
        lines = lines[:-1]
    return lines, trailing_newline


def split_front_matter_lines(lines: list[str]) -> tuple[list[str] | None, list[str]]:
    """Return front-matter inner lines (or None) and body lines."""

    if lines and lines[0].strip() == "---":
        for index in range(1, len(lines)):
            if lines[index].strip() == "---":
                return lines[1:index], lines[index + 1 :]
    return None, lines


def _marker_indices(lines: list[str], start: str, end: str) -> tuple[int, int] | None:
    starts = [i for i, line in enumerate(lines) if line.strip() == start]
    ends = [i for i, line in enumerate(lines) if line.strip() == end]
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        raise CardFormatError(f"unbalanced generated section markers: {start!r} / {end!r}")
    return starts[0], ends[0]


def _strip_top_level_blocks(lines: list[str], keys: frozenset[str]) -> list[str]:
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        match = _TOP_LEVEL_KEY_RE.match(line)
        if match is not None and match.group(1) in keys:
            index += 1
            while index < len(lines):
                nxt = lines[index]
                if nxt.startswith((" ", "\t", "- ")):
                    index += 1
                else:
                    break
            continue
        kept.append(line)
        index += 1
    return kept


def _generated_yaml_block(declaration: dict) -> list[str]:
    yaml_text = metadata_yaml(declaration)
    if not yaml_text:
        return []
    return [GENERATED_START_YAML] + yaml_text.rstrip("\n").split("\n") + [GENERATED_END_YAML]


def _generated_body_block(declaration: dict) -> list[str]:
    body_text = body_section(declaration)
    return [GENERATED_START_MD] + body_text.rstrip("\n").split("\n") + [GENERATED_END_MD]


def _replace_yaml_region(fm_lines: list[str], block: list[str]) -> list[str]:
    markers = _marker_indices(fm_lines, GENERATED_START_YAML, GENERATED_END_YAML)
    if markers is not None:
        start, end = markers
        return fm_lines[:start] + block + fm_lines[end + 1 :]
    cleaned = _strip_top_level_blocks(fm_lines, _YAML_KEYS)
    if not block:
        return cleaned
    return cleaned + block


def _replace_body_region(body_lines: list[str], block: list[str]) -> list[str]:
    markers = _marker_indices(body_lines, GENERATED_START_MD, GENERATED_END_MD)
    if markers is not None:
        start, end = markers
        return body_lines[:start] + block + body_lines[end + 1 :]
    heading_index = None
    for index, line in enumerate(body_lines):
        if line.rstrip() == SCHEMA_HEADING:
            heading_index = index
            break
    if heading_index is not None:
        next_heading = None
        for index in range(heading_index + 1, len(body_lines)):
            if body_lines[index].startswith("## "):
                next_heading = index
                break
        if next_heading is None:
            return body_lines[:heading_index] + block
        return body_lines[:heading_index] + block + [""] + body_lines[next_heading:]
    updated = list(body_lines)
    if updated and updated[-1] != "":
        updated.append("")
    updated.extend(block)
    return updated


def apply_declaration(readme_text: str, declaration: dict) -> str:
    """Return README text with generated sections updated and user Markdown preserved."""

    lines, trailing_newline = _split_lines(readme_text)
    fm_lines, body_lines = split_front_matter_lines(lines)
    had_front_matter = fm_lines is not None
    yaml_block = _generated_yaml_block(declaration)
    if had_front_matter:
        fm_out = _replace_yaml_region(list(fm_lines), yaml_block)
    else:
        fm_out = list(yaml_block)
    has_front_matter = had_front_matter or bool(fm_out)

    body_block = _generated_body_block(declaration)
    body_out = _replace_body_region(list(body_lines), body_block)

    out_lines: list[str] = []
    if has_front_matter:
        out_lines = ["---"] + fm_out + ["---"]
        if body_out:
            if not had_front_matter:
                out_lines.append("")
            out_lines.extend(body_out)
    else:
        out_lines = body_out
    if readme_text == "" and out_lines:
        trailing_newline = True
    result = "\n".join(out_lines) + ("\n" if trailing_newline else "")
    if result == readme_text:
        return readme_text
    return result


def render_readme(declaration: dict, user_markdown: str = "") -> str:
    """Render a fresh card README around optional user-written Markdown."""

    seed = user_markdown
    if seed and not seed.endswith("\n"):
        seed += "\n"
    return apply_declaration(seed, declaration)


def _extract_generated_yaml(fm_lines: list[str]) -> list[str] | None:
    markers = _marker_indices(fm_lines, GENERATED_START_YAML, GENERATED_END_YAML)
    if markers is None:
        return None
    start, end = markers
    return fm_lines[start + 1 : end]


def _extract_dataset_info_block(fm_lines: list[str]) -> list[str] | None:
    start = None
    for index, line in enumerate(fm_lines):
        if line.startswith("dataset_info:"):
            start = index
            break
    if start is None:
        return None
    out = [fm_lines[start]]
    for line in fm_lines[start + 1 :]:
        if line.startswith((" ", "\t", "- ")):
            out.append(line)
        else:
            break
    return out


def _features_from_dataset_info(doc: object, config_name: str) -> list | None:
    if not isinstance(doc, dict):
        raise CardFormatError("generated card YAML must be a mapping")
    info = doc.get("dataset_info")
    if info is None:
        return None
    if isinstance(info, dict):
        features = info.get("features")
        if features is None:
            return None
        if not isinstance(features, list):
            raise CardFormatError("dataset_info features must be a list")
        return features
    if isinstance(info, list):
        candidates: list[dict] = []
        for entry in info:
            if not isinstance(entry, dict):
                raise CardFormatError("dataset_info entries must be mappings")
            if entry.get("config_name") == config_name:
                features = entry.get("features")
                if isinstance(features, list):
                    return features
            candidates.append(entry)
        for entry in candidates:
            features = entry.get("features")
            if isinstance(features, list):
                return features
        return None
    raise CardFormatError("dataset_info must be a mapping or a list of config entries")


def readme_schema(readme_text: str, config_name: str = "default") -> TypeNode:
    """Parse the viewer schema declared in a README's front matter."""

    lines, _ = _split_lines(readme_text)
    fm_lines, _ = split_front_matter_lines(lines)
    if fm_lines is None:
        return TypeNode(kinds={"struct"})
    yaml_lines = _extract_generated_yaml(fm_lines)
    if yaml_lines is None:
        yaml_lines = _extract_dataset_info_block(fm_lines)
    if not yaml_lines:
        return TypeNode(kinds={"struct"})
    doc = parse_yaml_lines(yaml_lines)
    features = _features_from_dataset_info(doc, config_name)
    if not features:
        return TypeNode(kinds={"struct"})
    return declaration_schema(features)
