"""Interactive manual-page viewer with a command entry field."""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import webbrowser
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional


class CommandViewerError(RuntimeError):
    """Raised when the interactive page viewer cannot be started."""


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


def parse_command(command: str) -> list[str]:
    """Split a command line into arguments without invoking a shell."""
    try:
        arguments = shlex.split(command)
    except ValueError as exc:
        raise CommandViewerError(f"invalid command: {exc}") from exc
    if not arguments:
        raise CommandViewerError("enter a command before selecting Execute")
    return arguments


def _search_matches(lines: list[str], query: str) -> list[tuple[int, int]]:
    if not query:
        return []
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    return [
        (line_number, match.start())
        for line_number, line in enumerate(lines)
        for match in pattern.finditer(line)
    ]


def _next_match(
    matches: list[tuple[int, int]],
    current: Optional[tuple[int, int]],
    direction: int,
    start_line: int = 0,
) -> Optional[tuple[int, int]]:
    if not matches:
        return None
    if current is None:
        if direction > 0:
            return next((match for match in matches if match[0] >= start_line), matches[0])
        return next((match for match in reversed(matches) if match[0] <= start_line), matches[-1])
    if direction > 0:
        index = bisect_right(matches, current)
        return matches[index] if index < len(matches) else matches[0]
    index = bisect_left(matches, current) - 1
    return matches[index] if index >= 0 else matches[-1]


def _choose_item(screen, curses, title: str, items: list[str]) -> Optional[int]:
    if not items:
        return None
    selected = 0
    screen.keypad(True)
    while True:
        height, width = screen.getmaxyx()
        screen.erase()
        _write(screen, 0, 0, title, width - 1, curses.A_BOLD)
        visible_height = min(max(1, height - 3), len(items))
        selected = min(selected, len(items) - 1)
        start = max(
            0, min(selected - visible_height + 1, len(items) - visible_height)
        )
        for row, item in enumerate(items[start : start + visible_height], start=1):
            attribute = curses.A_REVERSE if start + row - 1 == selected else 0
            _write(screen, row, 0, item, width - 1, attribute)
        _write(screen, height - 1, 0, "Enter: open  Esc: return", width - 1)
        screen.refresh()
        key = screen.get_wch()
        if key == "\x1b":
            return None
        if key in ("\n", "\r", getattr(curses, "KEY_ENTER", -1)):
            return selected
        if key in (getattr(curses, "KEY_UP", -1), "k", "y"):
            selected = max(0, selected - 1)
        elif key in (getattr(curses, "KEY_DOWN", -1), "j", "e"):
            selected = min(len(items) - 1, selected + 1)
        elif key == getattr(curses, "KEY_PPAGE", -1):
            selected = max(0, selected - visible_height)
        elif key == getattr(curses, "KEY_NPAGE", -1):
            selected = min(len(items) - 1, selected + visible_height)


def _show_tutorial(
    screen,
    curses,
    start_page: int = 0,
    notoc: bool = False,
) -> None:
    tutorials = [
        [
            "Manual page viewing",
            "",
            "- Up/Down, j/k: scroll one line",
            "- Page Up/Down: scroll one page",
            "- g / G: jump to the top / bottom",
            "- Left/Right: scroll horizontally",
            "- / or ?: search; n / N: next / previous match",
            *(
                []
                if notoc
                else [
                    "- The table of contents follows NAME and starts collapsed.",
                    "- Tab / Shift+Tab: focus links; arrows move to previous/next links.",
                    "- Enter / o: expand/collapse contents or open a focused link.",
                    "- Section headings return to contents.",
                ]
            ),
            "- t: choose a section.",
            "- s: history; [ / ]: page history",
            "- q / Esc: return from a linked page, or close the viewer",
        ],
        [
            "Creating and running a command",
            "",
            "- From the page, press c or F2 to open the command box.",
            "- Type a command in the box at the top of the page.",
            "- Left/Right, Home/End: move the cursor.",
            "- Backspace/Delete: edit; Ctrl+U: clear the command.",
            "- Up/Down, Page Up/Down: scroll the manual page.",
            "- Enter: review the Execute and Cancel options.",
            "- Select Execute to run; Esc returns without running.",
            "- Arguments are parsed without shell expansion or operators.",
        ],
    ]
    current = start_page
    scroll = 0
    height, width = screen.getmaxyx()
    while True:
        screen.erase()
        visible_height = max(0, height - 2)
        lines = tutorials[current]
        max_scroll = max(0, len(lines) - visible_height)
        scroll = min(scroll, max_scroll)
        for row, line in enumerate(lines[scroll : scroll + visible_height]):
            attribute = curses.A_BOLD if scroll == 0 and row == 0 else 0
            _write(screen, row, 0, line, width - 1, attribute)
        _write(
            screen,
            height - 1,
            0,
            f"Tutorial {current + 1}/2  Up/Dn scroll  Left/Right switch  Enter next  F1/Esc return",
            width - 1,
        )
        screen.refresh()
        key = screen.get_wch()
        if key in ("\x1b", "q", "Q", getattr(curses, "KEY_F1", -1)):
            return
        if key in (getattr(curses, "KEY_UP", -1), getattr(curses, "KEY_DOWN", -1)):
            delta = -1 if key == getattr(curses, "KEY_UP", -1) else 1
            scroll = min(max(0, scroll + delta), max_scroll)
        elif key in (getattr(curses, "KEY_PPAGE", -1), getattr(curses, "KEY_NPAGE", -1)):
            delta = -visible_height if key == getattr(curses, "KEY_PPAGE", -1) else visible_height
            scroll = min(max(0, scroll + delta), max_scroll)
        if key in (
            "\n",
            "\r",
            " ",
            getattr(curses, "KEY_ENTER", -1),
            getattr(curses, "KEY_RIGHT", -1),
        ):
            current = min(len(tutorials) - 1, current + 1)
            scroll = 0
        elif key == getattr(curses, "KEY_LEFT", -1):
            current = max(0, current - 1)
            scroll = 0


def _write(screen, row: int, column: int, text: str, width: int, attribute: int = 0):
    height, screen_width = screen.getmaxyx()
    available = min(width, screen_width - column)
    if 0 <= row < height and available > 0:
        screen.addnstr(row, column, text, available, attribute)


def _open_link(
    link: _PageLink,
    page_loader: Optional[PageLoader],
    notoc: bool = False,
) -> tuple[Optional[_Page], str]:
    if link.kind == "man":
        if page_loader is None:
            return None, "Manual-page links are unavailable."
        loaded = page_loader(link.target, link.section)
        if loaded is None:
            return None, f"Manual page not found: {link.target}({link.section})"
        title, text = loaded
        return _page_document(text, title, notoc=notoc), f"Opened {title}"
    target = f"mailto:{link.target}" if link.kind == "email" else link.target
    if link.kind == "file":
        target = Path(target).resolve().as_uri()
    try:
        opened = webbrowser.open(target)
    except (OSError, webbrowser.Error) as exc:
        return None, f"Unable to open {link.target}: {exc}"
    if not opened:
        return None, f"No handler available for {link.target}"
    return None, f"Opened {link.target}"


def _toc_link_indices(page: _Page) -> list[int]:
    if page.toc_line is None:
        return []
    toc_end = page.toc_line + len(page.sections)
    return [
        index
        for index, link in enumerate(page.links)
        if link.kind == "toc-toggle"
        or (
            page.toc_expanded
            and link.kind == "section"
            and page.toc_line < link.line <= toc_end
        )
    ]


def _link_matching_search(
    page: _Page, match: Optional[tuple[int, int]], query: str
) -> Optional[int]:
    if match is None or not query:
        return None
    line_number, match_start = match
    match_end = match_start + len(query)
    return next(
        (
            index
            for index, link in enumerate(page.links)
            if link.line == line_number
            and match_start < link.end
            and link.start < match_end
        ),
        None,
    )


def _draw(
    screen,
    page: _Page,
    command: list[str],
    cursor: int,
    scroll: int,
    status: str,
    command_mode: bool,
    confirming: bool,
    selected_option: int,
    attributes: dict[str, int],
    horizontal_scroll: int,
    focused_link: Optional[int],
    search_query: str,
    search_active: bool,
    search_matches: list[tuple[int, int]],
) -> tuple[int, int]:
    height, width = screen.getmaxyx()
    screen.erase()
    if height < 6 or width < 12:
        _write(screen, 0, 0, "Resize terminal to view manual page", width - 1)
        screen.refresh()
        return scroll, 0

    if command_mode:
        prompt = "| "
        field_width = max(1, width - len(prompt) - 2)
        command_text = "".join(command)
        field_start = max(0, cursor - field_width + 1)
        visible_command = command_text[field_start : field_start + field_width]
        _write(
            screen,
            0,
            0,
            "+-- Command " + "-" * max(0, width - 14) + "+",
            width - 1,
            attributes["header"],
        )
        _write(screen, 1, 0, prompt, width - 1, attributes["header"])
        _write(
            screen,
            1,
            len(prompt),
            visible_command,
            field_width,
            attributes["entry"],
        )
        _write(screen, 1, width - 2, "|", 1, attributes["header"])
        _write(
            screen,
            2,
            0,
            "+" + "-" * (width - 3) + "+",
            width - 1,
            attributes["header"],
        )
        screen.move(1, min(width - 3, len(prompt) + cursor - field_start))
        page_top = 3
        page_height = max(1, height - 5)
    else:
        page_top = 0
        page_height = max(1, height - 2)
    max_scroll = max(0, len(page.lines) - page_height)
    scroll = min(max(scroll, 0), max_scroll)
    section_lines = {line_number for _heading, line_number in page.sections}
    command_spans_by_line: dict[int, list[tuple[int, int]]] = {}
    for line_number, start, end in page.command_spans:
        command_spans_by_line.setdefault(line_number, []).append((start, end))
    search_matches_by_line: dict[int, list[int]] = {}
    for match_line, match_start in search_matches:
        search_matches_by_line.setdefault(match_line, []).append(match_start)
    links_by_line: dict[int, list[tuple[int, _PageLink]]] = {}
    for link_index, link in enumerate(page.links):
        links_by_line.setdefault(link.line, []).append((link_index, link))
    for row, line_number in enumerate(
        range(scroll, min(len(page.lines), scroll + page_height))
    ):
        line = page.lines[line_number]
        if line_number == page.toc_line:
            line_attribute = attributes["section"]
        else:
            line_attribute = (
                attributes["section"]
                if line_number in section_lines
                else attributes["name"]
                if line_number in page.name_lines
                else attributes["option"]
                if line_number in page.option_lines
                else attributes["term"]
                if line_number in page.term_lines
                else 0
            )
        _write(
            screen,
            page_top + row,
            0,
            line[horizontal_scroll:],
            width - 1,
            line_attribute,
        )
        for span_start, span_end in command_spans_by_line.get(line_number, ()):
            start = max(span_start, horizontal_scroll)
            end = min(span_end, horizontal_scroll + width - 1)
            if start < end:
                _write(
                    screen,
                    page_top + row,
                    start - horizontal_scroll,
                    line[start:end],
                    end - start,
                    attributes["command"],
                )
        for match_start in search_matches_by_line.get(line_number, ()):
            match_end = match_start + len(search_query)
            start = max(match_start, horizontal_scroll)
            end = min(match_end, horizontal_scroll + width - 1)
            if start < end:
                _write(
                    screen,
                    page_top + row,
                    start - horizontal_scroll,
                    line[start:end],
                    end - start,
                    attributes["search"],
                )
        for link_index, link in links_by_line.get(line_number, ()):
            start = max(link.start, horizontal_scroll)
            end = min(link.end, horizontal_scroll + width - 1)
            if start < end:
                attribute = (
                    attributes["selected"]
                    if link_index == focused_link
                    else attributes["link"]
                )
                if link.kind in {"toc", "toc-toggle"}:
                    attribute |= line_attribute
                if any(
                    start < link.end and link.start < end
                    for start, end in command_spans_by_line.get(line_number, ())
                ):
                    attribute |= attributes["command"]
                _write(
                    screen,
                    page_top + row,
                    start - horizontal_scroll,
                    line[start:end],
                    end - start,
                    attribute,
                )

    if confirming:
        _write(screen, height - 2, 0, "Select:", width - 1, attributes["status"])
        options = ("Execute", "Cancel")
        for index, option in enumerate(options):
            attribute = attributes["selected"] if index == selected_option else 0
            _write(
                screen,
                height - 2,
                9 + index * 12,
                f"[{option}]",
                width - 10 - index * 12,
                attribute,
            )
    else:
        active_status = f"/{search_query}" if search_active else status
        if not command_mode and focused_link is not None:
            link = page.links[focused_link]
            active_status = f"{link.kind}: {link.target}"
        if not command_mode and not search_active and focused_link is None:
            active_status = (
                f"{active_status}  |  {page.title} "
                f"line {min(scroll + 1, len(page.lines))}/{len(page.lines)}"
            )
        _write(screen, height - 2, 0, active_status, width - 1, attributes["status"])
    if confirming:
        footer = "F1 help  Left/Right or Tab choose  Enter confirm  Esc return"
    elif command_mode:
        footer = "F1 help  Enter review  Esc return  Arrows edit/scroll  Ctrl+U clear"
    else:
        footer = (
            "Up/Dn scroll  / search  Tab/Enter links  c command  "
            "F1 tutorial  q quit"
        )
    _write(
        screen,
        height - 1,
        0,
        footer.ljust(width - 1),
        width - 1,
        attributes["footer"],
    )
    screen.refresh()
    return scroll, page_height


def _viewer_color_attributes(curses) -> dict[str, int]:
    bold = curses.A_BOLD
    attributes = {
        "header": bold,
        "footer": bold,
        "section": bold | getattr(curses, "A_UNDERLINE", 0),
        "name": bold,
        "option": bold,
        "term": bold,
        "command": bold,
    }
    try:
        if not curses.has_colors():
            return attributes
        curses.start_color()
        try:
            curses.use_default_colors()
            background = -1
        except (AttributeError, curses.error):
            background = curses.COLOR_BLACK
        curses.init_pair(6, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(7, curses.COLOR_BLACK, curses.COLOR_CYAN)
        colored = {
            "header": curses.color_pair(6) | curses.A_BOLD,
            "footer": curses.color_pair(7) | curses.A_BOLD,
            "section": attributes["section"],
            "name": attributes["name"],
            "option": attributes["option"],
            "term": attributes["term"],
            "command": attributes["command"],
        }
        if getattr(curses, "COLOR_PAIRS", 0) > 10:
            for pair, foreground in (
                (8, curses.COLOR_GREEN),
                (9, curses.COLOR_CYAN),
                (10, curses.COLOR_YELLOW),
            ):
                curses.init_pair(pair, foreground, background)
            colored.update(
                section=curses.color_pair(9) | attributes["section"],
                name=curses.color_pair(8) | curses.A_BOLD,
                option=curses.color_pair(10) | curses.A_BOLD,
                command=curses.color_pair(8) | curses.A_BOLD,
            )
        return colored
    except (curses.error, AttributeError):
        return attributes


def _page_screen(
    screen, initial_page: _Page, page_loader: Optional[PageLoader], curses
) -> Optional[list[str]]:
    screen.keypad(True)
    try:
        curses.mousemask(curses.BUTTON1_CLICKED)
    except (AttributeError, curses.error):
        pass
    attributes = {
        **_viewer_color_attributes(curses),
        "entry": curses.A_REVERSE | curses.A_BOLD,
        "selected": curses.A_REVERSE | curses.A_BOLD,
        "status": curses.A_BOLD,
        "link": getattr(curses, "A_UNDERLINE", curses.A_BOLD),
        "search": getattr(curses, "A_STANDOUT", curses.A_REVERSE),
    }
    history = [initial_page]
    history_return_focus: list[Optional[int]] = [None]
    history_index = 0
    page = initial_page
    command: list[str] = []
    cursor = 0
    scroll = 0
    horizontal_scroll = 0
    focused_link: Optional[int] = None
    status = "Press c or F2 to build a command."
    command_mode = False
    confirming = False
    selected_option = 0
    search_active = False
    search_direction = 1
    search_query = ""
    last_search = ""
    search_match: Optional[tuple[int, int]] = None
    search_matches: list[tuple[int, int]] = []
    search_origin = 0
    previous_search_match: Optional[tuple[int, int]] = None
    try:
        curses.curs_set(0)
    except curses.error:
        pass

    while True:
        page = history[history_index]
        _height, screen_width = screen.getmaxyx()
        max_horizontal = max(
            (len(line) for line in page.lines), default=0
        ) - screen_width + 1
        horizontal_scroll = min(horizontal_scroll, max(0, max_horizontal))
        scroll, page_height = _draw(
            screen,
            page,
            command,
            cursor,
            scroll,
            status,
            command_mode,
            confirming,
            selected_option,
            attributes,
            horizontal_scroll,
            focused_link,
            search_query,
            search_active,
            search_matches,
        )
        key = screen.get_wch()

        if key == getattr(curses, "KEY_MOUSE", -1):
            if search_active or command_mode or confirming:
                continue
            try:
                _device, mouse_x, mouse_y, _z, button_state = curses.getmouse()
            except curses.error:
                continue
            if not button_state & getattr(curses, "BUTTON1_CLICKED", 0):
                continue
            if not 0 <= mouse_y < page_height:
                continue
            line_number = scroll + mouse_y
            column = mouse_x + horizontal_scroll
            clicked_link = next(
                (
                    index
                    for index, link in enumerate(page.links)
                    if link.line == line_number
                    and link.start <= column < link.end
                ),
                None,
            )
            if clicked_link is None:
                continue
            focused_link = clicked_link
            key = "\n"

        if search_active:
            if key in ("\n", "\r", getattr(curses, "KEY_ENTER", -1)):
                last_search = search_query
                search_active = False
                focused_link = _link_matching_search(page, search_match, search_query)
                if focused_link is not None:
                    link = page.links[focused_link]
                    target = (
                        f"{link.target}({link.section})"
                        if link.kind == "man" and link.section
                        else link.target
                    )
                    status = f"Selected {target}; press Enter to open."
                else:
                    status = (
                        f"Search: {last_search}"
                        if search_match is not None
                        else f"No match: {last_search}"
                    )
            elif key == "\x1b":
                search_active = False
                search_query = last_search
                search_matches = _search_matches(page.lines, search_query)
                search_match = previous_search_match
                scroll = search_origin
                status = "Search cancelled."
            elif key in (getattr(curses, "KEY_BACKSPACE", -1), "\x7f", "\b"):
                search_query = search_query[:-1]
                search_matches = _search_matches(page.lines, search_query)
                search_match = _next_match(
                    search_matches,
                    None,
                    search_direction,
                    search_origin
                    if search_direction > 0
                    else search_origin + page_height,
                )
            elif key == "\x15":
                search_query = ""
                search_matches = []
                search_match = None
            elif isinstance(key, str) and key.isprintable():
                search_query += key
                search_matches = _search_matches(page.lines, search_query)
                search_match = _next_match(
                    search_matches,
                    None,
                    search_direction,
                    search_origin
                    if search_direction > 0
                    else search_origin + page_height,
                )
            if search_match is not None:
                scroll = min(search_match[0], max(0, len(page.lines) - page_height))
            continue

        if confirming:
            if key == getattr(curses, "KEY_F1", -1):
                _show_tutorial(screen, curses, start_page=1)
            elif key == "\x1b":
                confirming = False
                status = "Command not executed."
            elif key in ("\n", "\r", getattr(curses, "KEY_ENTER", -1)):
                if selected_option == 0:
                    try:
                        return parse_command("".join(command))
                    except CommandViewerError as exc:
                        confirming = False
                        status = str(exc)
                else:
                    confirming = False
                    status = "Command not executed."
            elif key in (
                "\t",
                getattr(curses, "KEY_RIGHT", -1),
                getattr(curses, "KEY_LEFT", -1),
            ):
                selected_option = 1 - selected_option
            continue

        if command_mode:
            if key == getattr(curses, "KEY_F1", -1):
                _show_tutorial(screen, curses, start_page=1)
            elif key == "\x1b":
                command_mode = False
                status = "Command entry closed."
                try:
                    curses.curs_set(0)
                except curses.error:
                    pass
            elif key in ("\n", "\r", getattr(curses, "KEY_ENTER", -1)):
                confirming = True
                selected_option = 0
            elif key == getattr(curses, "KEY_UP", -1):
                scroll = max(0, scroll - 1)
            elif key == getattr(curses, "KEY_DOWN", -1):
                scroll = min(max(0, len(page.lines) - page_height), scroll + 1)
            elif key == getattr(curses, "KEY_PPAGE", -1):
                scroll = max(0, scroll - page_height)
            elif key == getattr(curses, "KEY_NPAGE", -1):
                scroll = min(max(0, len(page.lines) - page_height), scroll + page_height)
            elif key == getattr(curses, "KEY_LEFT", -1):
                cursor = max(0, cursor - 1)
            elif key == getattr(curses, "KEY_RIGHT", -1):
                cursor = min(len(command), cursor + 1)
            elif key == getattr(curses, "KEY_HOME", -1):
                cursor = 0
            elif key == getattr(curses, "KEY_END", -1):
                cursor = len(command)
            elif key in (getattr(curses, "KEY_BACKSPACE", -1), "\x7f", "\b"):
                if cursor:
                    del command[cursor - 1]
                    cursor -= 1
            elif key == getattr(curses, "KEY_DC", -1):
                if cursor < len(command):
                    del command[cursor]
            elif key == "\x15":
                command.clear()
                cursor = 0
            elif isinstance(key, str) and key.isprintable():
                command.insert(cursor, key)
                cursor += 1
            continue

        if key in ("\x1b", "q", "Q"):
            if history_index == 0:
                return None
            child_index = history_index
            history_index -= 1
            page = history[history_index]
            focused_link = history_return_focus[child_index]
            scroll = 0
            horizontal_scroll = 0
            if focused_link is not None and focused_link < len(page.links):
                link = page.links[focused_link]
                scroll = min(link.line, max(0, len(page.lines) - page_height))
                target = (
                    f"{link.target}({link.section})"
                    if link.kind == "man" and link.section
                    else link.target
                )
                status = f"Returned to {target}."
            else:
                focused_link = None
                status = f"Returned to {page.title}."
            search_query = ""
            search_matches = []
            search_match = None
        if key in ("c", "C", ord("c"), ord("C"), getattr(curses, "KEY_F2", -1)):
            command_mode = True
            status = "Type a command, then press Enter to choose Execute or Cancel."
            try:
                curses.curs_set(1)
            except curses.error:
                pass
        elif key in ("/", "?"):
            search_active = True
            search_direction = 1 if key == "/" else -1
            search_query = ""
            search_origin = scroll
            previous_search_match = search_match
            search_match = None
            search_matches = []
        elif key in ("n", "N") and last_search:
            direction = 1 if key == "n" else -1
            search_matches = _search_matches(page.lines, last_search)
            search_match = _next_match(search_matches, search_match, direction)
            if search_match is not None:
                search_query = last_search
                focused_link = _link_matching_search(page, search_match, search_query)
                scroll = min(search_match[0], max(0, len(page.lines) - page_height))
                if focused_link is not None:
                    link = page.links[focused_link]
                    target = (
                        f"{link.target}({link.section})"
                        if link.kind == "man" and link.section
                        else link.target
                    )
                    status = f"Selected {target}; press Enter to open."
                else:
                    status = f"Search: {last_search}"
        elif key in (
            getattr(curses, "KEY_UP", -1),
            getattr(curses, "KEY_DOWN", -1),
            getattr(curses, "KEY_LEFT", -1),
            getattr(curses, "KEY_RIGHT", -1),
        ) and focused_link is not None:
            toc_indices = _toc_link_indices(page)
            navigation_indices = list(range(len(page.links)))
            current_index = navigation_indices.index(focused_link)
            direction = (
                -1
                if key in (
                    getattr(curses, "KEY_UP", -1),
                    getattr(curses, "KEY_LEFT", -1),
                )
                else 1
            )
            next_index = min(
                max(current_index + direction, 0),
                len(navigation_indices) - 1,
            )
            focused_link = navigation_indices[next_index]
            link = page.links[focused_link]
            if link.line < scroll:
                scroll = link.line
            elif link.line >= scroll + page_height:
                scroll = link.line - page_height + 1
            if focused_link in toc_indices:
                status = (
                    f"TOC: {link.target}"
                    if link.kind == "section"
                    else "TOC: expand/collapse"
                )
            else:
                status = f"{link.kind}: {link.target}"
        elif key in ("g", getattr(curses, "KEY_HOME", -1)):
            scroll = 0
        elif key in ("G", getattr(curses, "KEY_END", -1)):
            scroll = max(0, len(page.lines) - page_height)
        elif key in (getattr(curses, "KEY_UP", -1), "k", "y"):
            scroll = max(0, scroll - 1)
        elif key in (getattr(curses, "KEY_DOWN", -1), "j", "e"):
            scroll = min(max(0, len(page.lines) - page_height), scroll + 1)
        elif key in (getattr(curses, "KEY_PPAGE", -1), "b"):
            scroll = max(0, scroll - page_height)
        elif key in (getattr(curses, "KEY_NPAGE", -1), "f", " ", "\x06"):
            scroll = min(max(0, len(page.lines) - page_height), scroll + page_height)
        elif key == "\x04":
            scroll = min(
                max(0, len(page.lines) - page_height),
                scroll + max(1, page_height // 2),
            )
        elif key == "\x15":
            scroll = max(0, scroll - max(1, page_height // 2))
        elif key in ("h", "H", getattr(curses, "KEY_F1", -1)):
            _show_tutorial(screen, curses, notoc=page.notoc)
        elif key in (getattr(curses, "KEY_LEFT", -1), "<"):
            horizontal_scroll = max(0, horizontal_scroll - 8)
        elif key in (getattr(curses, "KEY_RIGHT", -1), ">"):
            horizontal_scroll += 8
        elif key in ("\t", getattr(curses, "KEY_BTAB", -1)):
            if page.links:
                direction = -1 if key == getattr(curses, "KEY_BTAB", -1) else 1
                if focused_link is None:
                    focused_link = 0 if direction > 0 else len(page.links) - 1
                else:
                    focused_link = (focused_link + direction) % len(page.links)
                link = page.links[focused_link]
                if link.line < scroll:
                    scroll = link.line
                elif link.line >= scroll + page_height:
                    scroll = link.line - page_height + 1
                status = f"{link.kind}: {link.target}"
        elif key in ("\n", "\r", "o") and focused_link is not None:
            opened_from_link = focused_link
            link = page.links[opened_from_link]
            if link.kind == "toc-toggle":
                expanded_page = _page_document(
                    page.source_text,
                    page.title,
                    toc_expanded=not page.toc_expanded,
                    notoc=page.notoc,
                )
                history[history_index] = expanded_page
                scroll = expanded_page.toc_line or 0
                horizontal_scroll = 0
                toc_indices = _toc_link_indices(expanded_page)
                focused_link = next(
                    (
                        index
                        for index in toc_indices
                        if expanded_page.links[index].kind == "toc-toggle"
                    ),
                    toc_indices[0] if toc_indices else None,
                )
                search_query = ""
                search_matches = _search_matches(expanded_page.lines, last_search)
                search_match = None
                status = (
                    "Table of contents expanded. Use arrows to move; Enter selects."
                    if expanded_page.toc_expanded
                    else "Table of contents collapsed."
                )
                linked_page = None
            elif link.kind == "toc":
                scroll = page.toc_line if page.toc_line is not None else 0
                horizontal_scroll = 0
                status = "Table of contents"
                linked_page = None
            elif link.kind == "section":
                section = next(
                    (
                        line_number
                        for heading, line_number in page.sections
                        if heading == link.target
                    ),
                    None,
                )
                linked_page = None
                if section is None:
                    status = f"Section not found: {link.target}"
                else:
                    scroll = section
                    status = f"Section: {link.target}"
            else:
                try:
                    linked_page, status = _open_link(link, page_loader, page.notoc)
                except (OSError, ValueError, CommandViewerError) as exc:
                    linked_page = None
                    status = str(exc)
            if link.kind != "toc-toggle":
                focused_link = None
            if link.kind == "section" and section is not None:
                focused_link = next(
                    (
                        index
                        for index, page_link in enumerate(page.links)
                        if page_link.kind == "toc" and page_link.line == section
                    ),
                    None,
                )
            if linked_page is not None:
                del history[history_index + 1 :]
                del history_return_focus[history_index + 1 :]
                history.append(linked_page)
                history_return_focus.append(opened_from_link)
                history_index += 1
                scroll = 0
                horizontal_scroll = 0
                search_query = ""
                last_search = ""
                search_matches = []
                search_match = None
        elif key in ("[", "]"):
            target_index = history_index + (-1 if key == "[" else 1)
            if 0 <= target_index < len(history):
                current_index = history_index
                history_index = target_index
                scroll = 0
                horizontal_scroll = 0
                focused_link = None
                if target_index < current_index:
                    focused_link = history_return_focus[current_index]
                    if focused_link is not None and focused_link < len(
                        history[history_index].links
                    ):
                        link = history[history_index].links[focused_link]
                        scroll = min(
                            link.line,
                            max(0, len(history[history_index].lines) - page_height),
                        )
                    else:
                        focused_link = None
                search_query = ""
                last_search = ""
                search_matches = []
                search_match = None
                status = f"History: {history[history_index].title}"
            else:
                status = "No page in that direction."
        elif key in ("t", "T") and page.sections:
            selected = _choose_item(
                screen,
                curses,
                "Table of contents",
                [heading for heading, _line in page.sections],
            )
            if selected is not None:
                scroll = page.sections[selected][1]
                status = f"Section: {page.sections[selected][0]}"
        elif key in ("s", "S") and len(history) > 1:
            selected = _choose_item(
                screen,
                curses,
                "Page history",
                [entry.title for entry in history],
            )
            if selected is not None:
                history_index = selected
                scroll = 0
                horizontal_scroll = 0
                focused_link = None
                search_query = ""
                last_search = ""
                search_matches = []
                search_match = None
                status = f"History: {history[history_index].title}"


def view_page(
    text: str,
    title: str = "Manual page",
    page_loader: Optional[PageLoader] = None,
    notoc: bool = False,
) -> Optional[list[str]]:
    """View a page and return a command selected from its command builder."""
    try:
        import curses
    except ImportError as exc:
        raise CommandViewerError(
            "interactive page viewing requires Python curses support"
        ) from exc
    try:
        return curses.wrapper(
            _page_screen,
            _page_document(text, title, notoc=notoc),
            page_loader,
            curses,
        )
    except curses.error as exc:
        raise CommandViewerError(
            f"unable to start the interactive page viewer: {exc}"
        ) from exc


def execute_command(arguments: list[str]) -> int:
    """Execute the explicitly selected command without shell interpretation."""
    try:
        return subprocess.run(arguments, check=False).returncode
    except OSError as exc:
        print(f"zman: unable to execute {arguments[0]!r}: {exc}", file=sys.stderr)
        return 127
