"""A keyboard-driven, color-capable manual-page selector."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional, Sequence


_APROPOS_LINE = re.compile(
    r"^\s*(?P<names>.+?)\s*\((?P<section>[^()]+)\)\s+-\s*(?P<description>.*)$"
)


class SelectionError(RuntimeError):
    """Raised when an interactive page selection cannot be displayed."""


@dataclass(frozen=True)
class ManPage:
    name: str
    section: str
    description: str
    search_text: str = field(default="", compare=False)

    @property
    def label(self) -> str:
        return f"{self.name}({self.section}) - {self.description}"


def parse_apropos_output(output: str) -> list[ManPage]:
    """Parse standard `man -k` output into selectable manual pages."""
    pages: list[ManPage] = []
    seen: set[tuple[str, str]] = set()
    for line in output.splitlines():
        match = _APROPOS_LINE.match(line)
        if match is None:
            continue
        name = match.group("names").split(",", 1)[0].strip()
        section = match.group("section").strip()
        key = (name, section)
        if name and section and key not in seen:
            pages.append(
                ManPage(name, section, match.group("description").strip())
            )
            seen.add(key)
    return pages


def filter_pages(
    pages: Sequence[ManPage], query: str, whole_word: bool = False
) -> list[ManPage]:
    if not query:
        return list(pages)
    if whole_word:
        pattern = re.compile(rf"(?<!\w){re.escape(query)}(?!\w)", re.IGNORECASE)
        return [
            page
            for page in pages
            if pattern.search(page.name)
            or pattern.search(page.description)
            or pattern.search(page.search_text)
        ]
    folded_query = query.casefold()
    return [
        page
        for page in pages
        if folded_query in page.label.casefold()
        or folded_query in page.search_text.casefold()
    ]


def rank_pages(pages: Sequence[ManPage], query: str) -> list[ManPage]:
    """Put the most direct name and description matches first, stably."""
    folded_query = query.casefold()

    def score(page: ManPage) -> int:
        name = page.name.casefold()
        description = page.description.casefold()
        content = page.search_text.casefold()
        if name == folded_query:
            return 0
        if name.startswith(folded_query):
            return 1
        if folded_query in name:
            return 2
        if description.startswith(folded_query):
            return 3
        if folded_query in description:
            return 4
        if folded_query in content:
            return 5
        return 6

    return [
        page
        for _index, page in sorted(
            enumerate(pages), key=lambda item: (score(item[1]), item[0])
        )
    ]


def _color_attributes(curses) -> dict[str, int]:
    attributes = {
        "header": curses.A_BOLD,
        "selected": curses.A_REVERSE | curses.A_BOLD,
        "status": curses.A_BOLD,
        "prompt": curses.A_UNDERLINE | curses.A_BOLD,
        "tutorial": curses.A_BOLD,
    }
    try:
        if not curses.has_colors():
            return attributes
        curses.start_color()
        try:
            curses.use_default_colors()
            background = -1
        except curses.error:
            background = curses.COLOR_BLACK
        colors = (
            (1, curses.COLOR_BLACK, curses.COLOR_CYAN),
            (2, curses.COLOR_YELLOW, background),
            (3, curses.COLOR_BLACK, curses.COLOR_WHITE),
            (4, curses.COLOR_GREEN, background),
            (5, curses.COLOR_MAGENTA, background),
        )
        for pair, foreground, background in colors:
            curses.init_pair(pair, foreground, background)
        return {
            "header": curses.color_pair(3) | curses.A_BOLD,
            "selected": curses.color_pair(1) | curses.A_BOLD,
            "status": curses.color_pair(2),
            "prompt": curses.color_pair(4) | curses.A_BOLD,
            "tutorial": curses.color_pair(5) | curses.A_BOLD,
        }
    except curses.error:
        return attributes


def _write(screen, y: int, text: str, width: int, attribute: int = 0) -> None:
    if width > 1:
        screen.addnstr(y, 0, text, width - 1, attribute)


def _draw(
    screen,
    pages: Sequence[ManPage],
    keyword: str,
    filter_text: str,
    find_text: str,
    selected: int,
    scroll: int,
    status: str,
    attributes: dict[str, int],
) -> tuple[list[ManPage], int]:
    height, width = screen.getmaxyx()
    screen.erase()
    if height < 5 or width < 2:
        _write(screen, 0, "Resize terminal to view manual pages", width)
        screen.refresh()
        return [], 0

    visible = filter_pages(pages, filter_text)
    selected = max(0, min(selected, len(visible) - 1)) if visible else 0
    list_top = 2
    list_height = max(1, height - 4)
    if selected < scroll:
        scroll = selected
    elif selected >= scroll + list_height:
        scroll = selected - list_height + 1

    header = f" ZMAN PAGES | Key: {keyword} | {len(visible)}/{len(pages)} "
    _write(screen, 0, header.ljust(width - 1), width, attributes["header"])
    prompt = f"Filter: {filter_text or '(none)'}  Find: {find_text or '(none)'}"
    _write(screen, 1, prompt, width, attributes["prompt"])

    if not visible:
        _write(screen, list_top, "No pages match the current filter.", width)
    else:
        for row, page in enumerate(visible[scroll : scroll + list_height]):
            index = scroll + row
            prefix = "> " if index == selected else "  "
            attribute = attributes["selected"] if index == selected else 0
            _write(
                screen,
                list_top + row,
                prefix + page.label,
                width,
                attribute,
            )

    if height > 2:
        _write(screen, height - 2, status, width, attributes["status"])
    if height > 3:
        footer = " Type: filter  /: find  Ctrl+N/P: next/previous  Enter: open  F1: tutorial  q: quit "
        _write(screen, height - 1, footer, width, attributes["header"])
    screen.refresh()
    return visible, scroll


def _prompt_find(screen, curses, width: int) -> str:
    text: list[str] = []
    while True:
        prompt = "Find: " + "".join(text)
        row = screen.getmaxyx()[0] - 2
        _write(screen, row, " " * max(0, width - 1), width)
        _write(screen, row, prompt, width)
        screen.refresh()
        key = screen.get_wch()
        if key in ("\n", "\r", getattr(curses, "KEY_ENTER", -1)):
            return "".join(text)
        if key == "\x1b":
            return ""
        if key in (getattr(curses, "KEY_BACKSPACE", -1), "\x7f", "\b"):
            if text:
                text.pop()
        elif key == "\x15":
            text.clear()
        elif isinstance(key, str) and key.isprintable():
            text.append(key)


def _find_match(
    pages: Sequence[ManPage], term: str, start: int, direction: int
) -> Optional[int]:
    if not pages or not term:
        return None
    folded_term = term.casefold()
    for offset in range(1, len(pages) + 1):
        index = (start + direction * offset) % len(pages)
        if folded_term in pages[index].label.casefold():
            return index
    return None


def _show_tutorial(screen, curses, attributes: dict[str, int]) -> None:
    lines = [
        "Manual page selection",
        "",
        "Type characters to filter the list; Backspace edits the filter.",
        "Ctrl+U clears the filter.",
        "/ prompts for a find term in the filtered list.",
        "Ctrl+N / Ctrl+P finds the next / previous match.",
        "Up/Down or Page Up/Page Down moves the selection.",
        "Enter opens the selected page.",
        "F1 shows this tutorial; q or Esc exits.",
        "",
        "Press any key to return.",
    ]
    height, width = screen.getmaxyx()
    box_height = min(height - 2, len(lines) + 2)
    box_width = min(width - 2, max(len(line) for line in lines) + 4)
    if box_height < 3 or box_width < 12:
        _write(screen, max(0, height - 2), "Terminal too small for tutorial", width)
        screen.refresh()
        screen.get_wch()
        return

    top = (height - box_height) // 2
    left = (width - box_width) // 2
    window = curses.newwin(box_height, box_width, top, left)
    window.attron(attributes["tutorial"])
    window.box()
    window.attroff(attributes["tutorial"])
    for row, line in enumerate(lines[: box_height - 2], start=1):
        attribute = attributes["tutorial"] if row == 1 else 0
        window.addnstr(row, 2, line, box_width - 4, attribute)
    window.refresh()
    window.get_wch()


def _selection_screen(screen, pages, keyword, curses):
    screen.keypad(True)
    attributes = _color_attributes(curses)
    filter_text = ""
    find_text = ""
    selected = 0
    scroll = 0
    status = "Type to filter; press / to find; F1 opens the tutorial."

    while True:
        visible, scroll = _draw(
            screen,
            pages,
            keyword,
            filter_text,
            find_text,
            selected,
            scroll,
            status,
            attributes,
        )
        selected = max(0, min(selected, len(visible) - 1)) if visible else 0
        key = screen.get_wch()

        if key == getattr(curses, "KEY_F1", -1):
            _show_tutorial(screen, curses, attributes)
        elif key in ("\x1b", "\x03"):
            if filter_text:
                filter_text = ""
                selected = 0
                scroll = 0
            else:
                return None
        elif key == "q" and not filter_text:
            return None
        elif key in ("\n", "\r", getattr(curses, "KEY_ENTER", -1)):
            return visible[selected] if visible else None
        elif key == getattr(curses, "KEY_UP", -1):
            selected = max(0, selected - 1)
        elif key == getattr(curses, "KEY_DOWN", -1):
            selected = min(len(visible) - 1, selected + 1) if visible else 0
        elif key == getattr(curses, "KEY_PPAGE", -1):
            selected = max(0, selected - max(1, screen.getmaxyx()[0] - 4))
        elif key == getattr(curses, "KEY_NPAGE", -1):
            selected = min(
                len(visible) - 1,
                selected + max(1, screen.getmaxyx()[0] - 4),
            ) if visible else 0
        elif key in (getattr(curses, "KEY_BACKSPACE", -1), "\x7f", "\b"):
            filter_text = filter_text[:-1]
            selected = 0
            scroll = 0
        elif key == "\x15":
            filter_text = ""
            selected = 0
            scroll = 0
        elif key == "/":
            find_text = _prompt_find(screen, curses, screen.getmaxyx()[1])
            match = _find_match(visible, find_text, selected - 1, 1)
            if match is None and find_text:
                status = f"No match for: {find_text}"
            elif match is not None:
                selected = match
                status = f"Find: {find_text}"
        elif key in ("\x0e", "\x10") and find_text:
            direction = 1 if key == "\x0e" else -1
            match = _find_match(visible, find_text, selected, direction)
            if match is not None:
                selected = match
                status = f"Find: {find_text}"
            else:
                status = f"No match for: {find_text}"
        elif isinstance(key, str) and key.isprintable():
            filter_text += key
            selected = 0
            scroll = 0
            status = "Type to filter; press / to find; F1 opens the tutorial."


def select_page(pages: Sequence[ManPage], keyword: str) -> Optional[ManPage]:
    try:
        import curses
    except ImportError as exc:
        raise SelectionError("interactive selection requires Python curses support") from exc
    try:
        return curses.wrapper(_selection_screen, list(pages), keyword, curses)
    except curses.error as exc:
        raise SelectionError(f"unable to start the selection screen: {exc}") from exc
