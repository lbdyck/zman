"""Interactive manual-page viewer with a command entry field."""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
import webbrowser
from bisect import bisect_left, bisect_right
from typing import Optional
from urllib.parse import urlparse

from zman.page_model import PageLoader, _Page, _page_document, _PageLink
from zman.viewer_draw import (
    _argument_preview,
    _draw,
    _next_cursor,
    _previous_cursor,
    _viewer_color_attributes,
    _write,
)

_OPENABLE_SCHEMES = frozenset({"http", "https", "mailto"})


class CommandViewerError(RuntimeError):
    """Raised when the interactive page viewer cannot be started."""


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
            "- Enter: review parsed arguments and choose Execute or Cancel.",
            "- Up/Down in the review: scroll the argument list.",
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
    if link.kind == "file":
        # Page text is untrusted: never hand local paths to a desktop handler.
        return None, f"Local path (not opened): {link.target}"
    target = f"mailto:{link.target}" if link.kind == "email" else link.target
    if urlparse(target).scheme.lower() not in _OPENABLE_SCHEMES:
        return None, f"Refusing to open unsupported link: {link.target}"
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
    parsed_command: list[str] = []
    preview_scroll = 0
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
        preview_lines = (
            _argument_preview(parsed_command, max(2, screen_width - 1))
            if confirming else []
        )
        scroll, page_height, preview_scroll = _draw(
            screen,
            curses,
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
            preview_lines,
            preview_scroll,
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
                    return parsed_command
                else:
                    confirming = False
                    status = "Command not executed."
            elif key in (getattr(curses, "KEY_UP", -1), getattr(curses, "KEY_PPAGE", -1)):
                step = page_height if key == getattr(curses, "KEY_PPAGE", -1) else 1
                preview_scroll = max(0, preview_scroll - step)
            elif key in (getattr(curses, "KEY_DOWN", -1), getattr(curses, "KEY_NPAGE", -1)):
                step = page_height if key == getattr(curses, "KEY_NPAGE", -1) else 1
                preview_scroll = min(
                    max(0, len(preview_lines) - page_height), preview_scroll + step
                )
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
                try:
                    parsed_command = parse_command("".join(command))
                except CommandViewerError as exc:
                    status = str(exc)
                else:
                    confirming = True
                    selected_option = 0
                    preview_scroll = 0
            elif key == getattr(curses, "KEY_UP", -1):
                scroll = max(0, scroll - 1)
            elif key == getattr(curses, "KEY_DOWN", -1):
                scroll = min(max(0, len(page.lines) - page_height), scroll + 1)
            elif key == getattr(curses, "KEY_PPAGE", -1):
                scroll = max(0, scroll - page_height)
            elif key == getattr(curses, "KEY_NPAGE", -1):
                scroll = min(max(0, len(page.lines) - page_height), scroll + page_height)
            elif key == getattr(curses, "KEY_LEFT", -1):
                cursor = _previous_cursor(command, cursor)
            elif key == getattr(curses, "KEY_RIGHT", -1):
                cursor = _next_cursor(command, cursor)
            elif key == getattr(curses, "KEY_HOME", -1):
                cursor = 0
            elif key == getattr(curses, "KEY_END", -1):
                cursor = len(command)
            elif key in (getattr(curses, "KEY_BACKSPACE", -1), "\x7f", "\b"):
                if cursor:
                    previous_cursor = _previous_cursor(command, cursor)
                    del command[previous_cursor:cursor]
                    cursor = previous_cursor
            elif key == getattr(curses, "KEY_DC", -1):
                if cursor < len(command):
                    del command[cursor:_next_cursor(command, cursor)]
            elif key == "\x15":
                command.clear()
                cursor = 0
            elif isinstance(key, str) and key.isprintable():
                command.insert(cursor, key)
                cursor = _next_cursor(command, cursor)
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
