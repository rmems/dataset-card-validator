"""A dependency-free reader for the YAML subset emitted for card metadata.

Supports block mappings, block sequences (including indentless sequences),
quoted and plain scalars, booleans, integers, and null. Flow collections and
anchors are intentionally rejected so a malformed card cannot be misread.
"""

from __future__ import annotations

import json
import re

from .errors import CardFormatError

_PLAIN_INT_RE = re.compile(r"^-?[0-9]+$")
_INLINE_KEY_RE = re.compile(r"""^(?:"(?:[^"\\]|\\.)*"|'[^']*'|[A-Za-z0-9_.-]+):(?:\s|$)""")


class _Token:
    __slots__ = ("indent", "text")

    def __init__(self, indent: int, text: str) -> None:
        self.indent = indent
        self.text = text


def _tokenize(lines: list[str]) -> list[_Token]:
    tokens: list[_Token] = []
    for raw in lines:
        line = raw.rstrip("\r")
        if line.strip() == "" or line.lstrip().startswith("#"):
            continue
        stripped = line.lstrip(" ")
        indent = len(line) - len(stripped)
        if "\t" in line[:indent]:
            raise CardFormatError("tabs are not supported in generated card YAML")
        tokens.append(_Token(indent, stripped.rstrip()))
    return tokens


class _Parser:
    def __init__(self, tokens: list[_Token]) -> None:
        self.tokens = tokens
        self.index = 0

    def peek(self) -> _Token | None:
        if self.index < len(self.tokens):
            return self.tokens[self.index]
        return None


def _is_sequence_entry(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _is_mapping_entry(text: str) -> bool:
    return _INLINE_KEY_RE.match(text) is not None


def _parse_key(text: str) -> str:
    value = _parse_scalar(text)
    if not isinstance(value, str) or value == "":
        raise CardFormatError(f"invalid YAML mapping key: {text!r}")
    return value


def _parse_scalar(text: str) -> object:
    text = text.strip()
    if text.startswith('"'):
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise CardFormatError(f"invalid quoted YAML scalar: {text!r}") from exc
    if len(text) >= 2 and text.startswith("'") and text.endswith("'"):
        return text[1:-1].replace("''", "'")
    low = text.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in {"null", "~"}:
        return None
    if _PLAIN_INT_RE.match(text):
        return int(text)
    if text != "" and text[0] in "[{":
        raise CardFormatError(f"flow-style YAML is not supported: {text!r}")
    return text


def _parse_mapping(parser: _Parser, indent: int) -> dict:
    mapping: dict = {}
    while True:
        token = parser.peek()
        if token is None or token.indent != indent or _is_sequence_entry(token.text):
            break
        if ":" not in token.text:
            raise CardFormatError(f"invalid YAML mapping line: {token.text!r}")
        key_text, _, rest = token.text.partition(":")
        key = _parse_key(key_text.strip())
        rest = rest.strip()
        parser.index += 1
        if rest:
            mapping[key] = _parse_scalar(rest)
            continue
        nxt = parser.peek()
        if nxt is not None and (
            nxt.indent > indent or (nxt.indent == indent and _is_sequence_entry(nxt.text))
        ):
            mapping[key] = _parse_block(parser, nxt.indent)
        else:
            mapping[key] = None
    return mapping


def _parse_inline_mapping(parser: _Parser, indent: int, rest: str) -> dict:
    key_text, _, value_text = rest.partition(":")
    key = _parse_key(key_text.strip())
    value_text = value_text.strip()
    item: dict = {}
    if value_text:
        item[key] = _parse_scalar(value_text)
    else:
        nxt = parser.peek()
        if nxt is not None and (
            nxt.indent > indent or (nxt.indent == indent and _is_sequence_entry(nxt.text))
        ):
            item[key] = _parse_block(parser, nxt.indent)
        else:
            item[key] = None
    item.update(_parse_mapping(parser, indent))
    return item


def _parse_sequence(parser: _Parser, indent: int) -> list:
    items: list = []
    while True:
        token = parser.peek()
        if token is None or token.indent != indent or not _is_sequence_entry(token.text):
            break
        rest = token.text[1:].strip()
        parser.index += 1
        if not rest:
            nxt = parser.peek()
            if nxt is not None and nxt.indent > indent:
                items.append(_parse_block(parser, nxt.indent))
            else:
                items.append(None)
        elif _is_mapping_entry(rest):
            items.append(_parse_inline_mapping(parser, indent + 2, rest))
        else:
            items.append(_parse_scalar(rest))
    return items


def _parse_block(parser: _Parser, indent: int) -> object:
    token = parser.peek()
    if token is None:
        return None
    if _is_sequence_entry(token.text):
        return _parse_sequence(parser, indent)
    return _parse_mapping(parser, indent)


def parse_yaml_lines(lines: list[str]) -> object:
    """Parse one YAML document expressed as lines."""

    tokens = _tokenize(lines)
    if not tokens:
        return {}
    parser = _Parser(tokens)
    value = _parse_block(parser, tokens[0].indent)
    leftover = parser.peek()
    if leftover is not None:
        raise CardFormatError(f"unexpected YAML content: {leftover.text!r}")
    return value
