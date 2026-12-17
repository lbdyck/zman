"""Curses drawing helpers for the interactive page viewer."""

from __future__ import annotations

import unicodedata
from typing import Optional

from zman.page_model import _Page, _PageLink


def _is_combining(character: str) -> bool:
    return unicodedata.category(character).startswith("M")


def _next_cursor(text: list[str], cursor: int) -> int:
    cursor = min(len(text), cursor + 1)
    while cursor < len(text) and _is_combining(text[cursor]):
        cursor += 1
    return cursor


def _previous_cursor(text: list[str], cursor: int) -> int:
    cursor = max(0, cursor - 1)
    while cursor > 0 and _is_combining(text[cursor]):
        cursor -= 1
    return cursor


def _cell_width(text: str) -> int:
    return sum(
        0 if unicodedata.category(char) in {"Mn", "Me"}
        else 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        for char in text
    )


def _argument_preview(arguments: list[str], width: int) -> list[str]:
    lines = []
    for index, argument in enumerate(arguments):
        line: list[str] = []
        cells = 0
        for character in f"{index}: {argument!r}":
            character_width = _cell_width(character)
            if cells + character_width > width:
                lines.append("".join(line))
                line = []
                cells = 0
            line.append(character)
            cells += character_width
        lines.append("".join(line))
    return lines


def _write(screen, row: int, column: int, text: str, width: int, attribute: int = 0):
    height, screen_width = screen.getmaxyx()
    available = min(width, screen_width - column)
    if 0 <= row < height and available > 0:
        screen.addnstr(row, column, text, available, attribute)


def _draw(
    screen,
    curses,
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
    preview_lines: list[str],
    preview_scroll: int,
) -> tuple[int, int, int]:
    height, width = screen.getmaxyx()
    screen.erase()
    if height < 6 or width < 12:
        _write(screen, 0, 0, "Resize terminal to view manual page", width - 1)
        screen.refresh()
        return scroll, 0, preview_scroll

    if command_mode:
        field_column = 3
        field_width = width - 6
        field_start = 0
        cursor_width = _cell_width("".join(command[:cursor]))
        while cursor_width >= field_width:
            next_start = _next_cursor(command, field_start)
            cursor_width -= _cell_width("".join(command[field_start:next_start]))
            field_start = next_start
        field_end = field_start
        visible_width = 0
        while field_end < len(command):
            next_end = _next_cursor(command, field_end)
            character_width = _cell_width("".join(command[field_end:next_end]))
            if visible_width + character_width > field_width:
                break
            visible_width += character_width
            field_end = next_end
        visible_command = "".join(command[field_start:field_end])
        border = attributes["header"]
        screen.hline(0, 1, curses.ACS_HLINE, width - 3, border)
        screen.hline(2, 1, curses.ACS_HLINE, width - 3, border)
        for row, left, right in (
            (0, curses.ACS_ULCORNER, curses.ACS_URCORNER),
            (1, curses.ACS_VLINE, curses.ACS_VLINE),
            (2, curses.ACS_LLCORNER, curses.ACS_LRCORNER),
        ):
            screen.addch(row, 0, left, border)
            screen.addch(row, width - 2, right, border)
        _write(screen, 0, 2, " Command ", width - 4, border)
        _write(screen, 1, 2, "<" if field_start else " ", 1, border)
        screen.addstr(
            1, field_column, visible_command + " " * (field_width - visible_width),
            attributes["entry"],
        )
        _write(screen, 1, width - 3, ">" if field_end < len(command) else " ", 1, border)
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
        preview_scroll = min(preview_scroll, max(0, len(preview_lines) - page_height))
        for row in range(page_height):
            index = preview_scroll + row
            line = preview_lines[index] if index < len(preview_lines) else ""
            screen.addstr(
                page_top + row, 0, line + " " * (width - 1 - _cell_width(line))
            )
        if width < 30:
            option = ("Execute", "Cancel")[selected_option]
            _write(screen, height - 2, 0, f"[{option}]", width - 1, attributes["selected"])
        else:
            _write(screen, height - 2, 0, "Select:", width - 1, attributes["status"])
            for index, option in enumerate(("Execute", "Cancel")):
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
        review_position = f"{preview_scroll + 1}-{min(preview_scroll + page_height, len(preview_lines))}/{len(preview_lines)}"
        footer = (
            f"Review {review_position}  Up/Dn scroll  Left/Right or Tab choose  Enter confirm  Esc return"
            if width >= 30 else f"{review_position} ^v <>"
        )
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
    if command_mode:
        screen.move(1, field_column + cursor_width)
    screen.refresh()
    return scroll, page_height, preview_scroll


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
