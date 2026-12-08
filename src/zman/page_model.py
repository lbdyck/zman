"""Page document model for the interactive viewer: links, sections and styling."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


@dataclass(frozen=True)
class _PageLink:
    line: int
    start: int
    end: int
    kind: str
    target: str
    section: Optional[str] = None


@dataclass(frozen=True)
class _Page:
    title: str
    lines: list[str]
    links: list[_PageLink]
    sections: list[tuple[str, int]]
    term_lines: frozenset[int]
    name_lines: frozenset[int]
    option_lines: frozenset[int]
    command_spans: frozenset[tuple[int, int, int]]
    toc_line: Optional[int]
    source_text: str
    toc_expanded: bool
    notoc: bool


_MAN_REFERENCE = re.compile(
    r"(?<![\w./-])(?P<name>[A-Za-z0-9_+.-]+)\s*\((?P<section>[0-9][A-Za-z0-9]*)\)"
)
_OPTION_LABEL = re.compile(
    r"^\s*-{1,2}[A-Za-z0-9][A-Za-z0-9-]*(?:\[[^\]\s]+\]|=[A-Za-z0-9_<>.-]+)?"
    r"(?:\s*,\s*-{1,2}[A-Za-z0-9][A-Za-z0-9-]*"
    r"(?:\[[^\]\s]+\]|=[A-Za-z0-9_<>.-]+)?)*\s*$"
)
_URL = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_LOCAL_PATH = re.compile(r"(?<!\w)(?:/|\./|\.\./|~/)[^\s,;<>]+")
_TABLE_MARKER = re.compile(r"T[{}]")
_STATUS_PLACEHOLDER = re.compile(r"\[\s*[A-Z]+\s*\]")
PageLoader = Callable[[str, Optional[str]], Optional[tuple[str, str]]]


def _page_document(
    text: str,
    title: str,
    toc_expanded: bool = False,
    notoc: bool = False,
) -> _Page:
    source_lines = text.splitlines()
    links: list[_PageLink] = []
    term_lines = frozenset(
        line_number
        for line_number, line in enumerate(source_lines[:-1])
        if line.strip()
        and len(line) - len(line.lstrip())
        < len(source_lines[line_number + 1])
        - len(source_lines[line_number + 1].lstrip())
    )
    sections = [
        (line.strip(), index)
        for index, line in enumerate(source_lines)
        if 2 <= len(line.strip()) <= 60
        and any(char.isalpha() for char in line)
        and line == line.lstrip()
        and line.strip() == line.strip().upper()
        and not _URL.match(line.strip())
        and not _TABLE_MARKER.search(line)
        and not _STATUS_PLACEHOLDER.fullmatch(line.strip())
    ]
    name_section = next(
        (line_number for heading, line_number in sections if heading == "NAME"),
        None,
    )
    if notoc:
        toc_insert_at = 0
        toc_heading = ""
        toc_lines: list[str] = []
        toc_leading_blank = False
        toc_line = None
        toc_offset = 0
        lines = source_lines
    else:
        toc_insert_at = (
            next(
                (
                    line_number
                    for _heading, line_number in sections
                    if name_section is not None and line_number > name_section
                ),
                len(source_lines),
            )
            if name_section is not None
            else 0
        )
        toc_heading = (
            "TABLE OF CONTENTS [-]" if toc_expanded else "TABLE OF CONTENTS [+]"
        )
        toc_lines = [toc_heading]
        if toc_expanded:
            toc_lines.extend(f"  {heading}" for heading, _ in sections)
        toc_lines.append("")
        toc_leading_blank = bool(
            sections and toc_insert_at and source_lines[toc_insert_at - 1].strip()
        )
        if toc_leading_blank:
            toc_lines.insert(0, "")
        toc_line = (
            toc_insert_at + int(toc_leading_blank) if sections else None
        )
        toc_offset = len(toc_lines) if sections else 0
        lines = (
            [
                *source_lines[:toc_insert_at],
                *toc_lines,
                *source_lines[toc_insert_at:],
            ]
            if sections
            else source_lines
        )

    def shift_line(line_number: int) -> int:
        return (
            line_number + toc_offset
            if sections and line_number >= toc_insert_at
            else line_number
        )

    shifted_sections = [
        (heading, shift_line(line_number)) for heading, line_number in sections
    ]
    section_line_numbers = {line_number for _heading, line_number in sections}
    section_patterns = [
        (
            heading,
            line_number,
            re.compile(
                rf"(?<!\w){re.escape(heading)}(?!\w)",
                re.IGNORECASE,
            ),
        )
        for heading, line_number in sections
    ]
    name_lines: set[int] = set()
    option_lines: set[int] = set()
    command_spans: set[tuple[int, int, int]] = set()
    for section_index, (heading, start) in enumerate(sections):
        end = (
            sections[section_index + 1][1]
            if section_index + 1 < len(sections)
            else len(source_lines)
        )
        if heading == "NAME":
            content_start = next(
                (
                    index
                    for index in range(start + 1, end)
                    if source_lines[index].strip()
                ),
                end,
            )
            for index in range(content_start, end):
                if not source_lines[index].strip():
                    break
                name_lines.add(index)
        elif (
            heading in {"OPTION", "OPTIONS"}
            or heading.endswith(" OPTIONS")
        ):
            option_lines.update(
                index for index in term_lines if start < index < end
            )
            option_lines.update(
                index
                for index in range(start + 1, end)
                if re.match(r"^\s*--?[A-Za-z0-9]", source_lines[index])
            )
        elif "COMMAND" in heading and "OPTION" not in heading:
            for index in range(start + 1, end):
                line = source_lines[index]
                if index in term_lines:
                    command_spans.add(
                        (index, len(line) - len(line.lstrip()), len(line.rstrip()))
                    )
                    continue
                match = re.match(
                    r"^(?P<indent>\s*)(?P<command>[A-Za-z][\w.+-]*)"
                    r"(?:\s+\(beta\))?(?=\s{2,}|$)",
                    line,
                    re.IGNORECASE,
                )
                if match and len(match.group("command")) < len(line.strip()):
                    command_spans.add(
                        (index, match.start("command"), match.end("command"))
                    )
    option_lines.update(
        index
        for index in term_lines
        if re.match(r"^-{1,2}[A-Za-z0-9]", source_lines[index].strip())
    )
    option_lines.update(
        index
        for index, line in enumerate(source_lines)
        if _OPTION_LABEL.fullmatch(line)
    )
    command_markers = [
        index
        for index, line in enumerate(source_lines)
        if re.fullmatch(r"\s*COMMAND:\s*", line, re.IGNORECASE)
    ]
    for start in command_markers:
        end = next(
            (line_number for _heading, line_number in sections if line_number > start),
            len(source_lines),
        )
        for index in range(start + 1, end):
            line = source_lines[index]
            if index in term_lines:
                command_spans.add(
                    (index, len(line) - len(line.lstrip()), len(line.rstrip()))
                )
                continue
            match = re.match(
                r"^(?P<indent>\s*)(?P<command>[A-Za-z][\w.+-]*)"
                r"(?:\s+\(beta\))?(?=\s{2,}|$)",
                line,
                re.IGNORECASE,
            )
            if match and len(match.group("command")) < len(line.strip()):
                command_spans.add(
                    (index, match.start("command"), match.end("command"))
                )
    man_reference_lines = re.compile(
        r"^(?P<indent>\s*)(?P<command>[A-Za-z0-9][A-Za-z0-9_.+-]*"
        r"\([0-9][A-Za-z0-9]*\))\s*$"
    )
    for index, line in enumerate(source_lines):
        match = man_reference_lines.match(line)
        if match:
            command_spans.add(
                (index, match.start("command"), match.end("command"))
            )
    if sections and not notoc:
        assert toc_line is not None
        links.append(
            _PageLink(
                toc_line,
                0,
                len(toc_heading),
                "toc-toggle",
                "collapse" if toc_expanded else "expand",
            )
        )
        if toc_expanded:
            for index, (heading, _line) in enumerate(sections):
                links.append(
                    _PageLink(
                        toc_line + index + 1,
                        2,
                        2 + len(heading),
                        "section",
                        heading,
                    )
                )
        for heading, line_number in shifted_sections:
            line = lines[line_number]
            start = len(line) - len(line.lstrip())
            links.append(
                _PageLink(
                    line_number,
                    start,
                    start + len(heading),
                    "toc",
                    "contents",
                )
            )
    for line_number, line in enumerate(lines):
        if toc_insert_at <= line_number < toc_insert_at + toc_offset:
            continue
        source_line_number = line_number
        if line_number >= toc_insert_at + toc_offset:
            source_line_number -= toc_offset
        occupied: list[tuple[int, int]] = []
        candidates: list[_PageLink] = []
        for match in _MAN_REFERENCE.finditer(line):
            candidates.append(
                _PageLink(
                    line_number,
                    match.start(),
                    match.end(),
                    "man",
                    match.group("name"),
                    match.group("section"),
                )
            )
        for match in _URL.finditer(line):
            value = match.group(0).rstrip(".,;:!?)]}")
            candidates.append(
                _PageLink(
                    line_number, match.start(), match.start() + len(value), "url", value
                )
            )
        for match in _EMAIL.finditer(line):
            candidates.append(
                _PageLink(line_number, match.start(), match.end(), "email", match.group())
            )
        reserved = [(link.start, link.end) for link in candidates]
        for match in _LOCAL_PATH.finditer(line):
            value = match.group(0).rstrip(".,;:!?)]}")
            if any(
                start < match.start() + len(value) and match.start() < end
                for start, end in reserved
            ):
                continue
            path = Path(value).expanduser()
            try:
                exists = path.exists()
            except OSError:
                exists = False
            if exists:
                candidates.append(
                    _PageLink(
                        line_number,
                        match.start(),
                        match.start() + len(value),
                        "file",
                        str(path),
                    )
                )
        for link in sorted(candidates, key=lambda item: (item.start, item.end)):
            if any(link.start < end and start < link.end for start, end in occupied):
                continue
            occupied.append((link.start, link.end))
            links.append(link)

        for heading, _heading_line, pattern in section_patterns:
            if (
                source_line_number in section_line_numbers
                or source_line_number in option_lines
            ):
                continue
            for match in pattern.finditer(line):
                if any(
                    match.start() < end and start < match.end()
                    for start, end in occupied
                ):
                    continue
                links.append(
                    _PageLink(
                        line_number,
                        match.start(),
                        match.end(),
                        "section",
                        heading,
                    )
                )
    return _Page(
        title,
        lines,
        sorted(links, key=lambda link: (link.line, link.start, link.end)),
        shifted_sections,
        frozenset(shift_line(index) for index in term_lines),
        frozenset(shift_line(index) for index in name_lines),
        frozenset(shift_line(index) for index in option_lines),
        frozenset(
            (shift_line(line), start, end) for line, start, end in command_spans
        ),
        toc_line,
        text,
        toc_expanded,
        notoc,
    )
