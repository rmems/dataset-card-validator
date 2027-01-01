"""Case-sensitive Hub-style glob matching shared by coverage and inventory checks."""

from __future__ import annotations

from fnmatch import fnmatchcase


def _glob_initial_row(pattern_parts: list[str]) -> list[bool]:
    row = [False] * (len(pattern_parts) + 1)
    row[0] = True
    for pattern_index, glob in enumerate(pattern_parts, 1):
        if glob == "**":
            row[pattern_index] = row[pattern_index - 1]
    return row


def _glob_advance_row(previous: list[bool], pattern_parts: list[str], part: str) -> list[bool]:
    current = [False] * (len(pattern_parts) + 1)
    for pattern_index, glob in enumerate(pattern_parts, 1):
        if glob == "**":
            current[pattern_index] = current[pattern_index - 1] or previous[pattern_index]
        else:
            current[pattern_index] = previous[pattern_index - 1] and fnmatchcase(part, glob)
    return current


def glob_matches(path: str, pattern: str) -> bool:
    """Match a repo-relative POSIX path with Hub-style glob semantics.

    `*` and `?` match within one path segment only. A segment consisting of
    `**` may consume zero or more complete segments.
    """

    path_parts = path.split("/")
    pattern_parts = pattern.split("/")
    previous = _glob_initial_row(pattern_parts)
    for part in path_parts:
        previous = _glob_advance_row(previous, pattern_parts, part)
    return previous[-1]
