"""Interactive manual-page viewer with a command entry field."""

from __future__ import annotations

import shlex
import subprocess
import sys
from typing import Optional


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


def _write(screen, row: int, column: int, text: str, width: int, attribute: int = 0):
    if width > 0:
        screen.addnstr(row, column, text, width, attribute)


def _draw(
    screen,
    lines: list[str],
    command: list[str],
    cursor: int,
    scroll: int,
    status: str,
    command_mode: bool,
    confirming: bool,
    selected_option: int,
    attributes: dict[str, int],
) -> tuple[int, int]:
    height, width = screen.getmaxyx()
    screen.erase()
    if height < 6 or width < 12:
        _write(screen, 0, 0, "Resize terminal to view manual page", width - 1)
        screen.refresh()
        return scroll, 0

    if command_mode:
        prompt = "Command: "
        field_width = max(1, width - len(prompt) - 1)
        command_text = "".join(command)
        field_start = max(0, cursor - field_width + 1)
        visible_command = command_text[field_start : field_start + field_width]
        _write(screen, 0, 0, prompt, width - 1, attributes["header"])
        _write(
            screen,
            0,
            len(prompt),
            visible_command,
            field_width,
            attributes["entry"],
        )
        screen.move(0, min(width - 2, len(prompt) + cursor - field_start))
        instructions = (
            "Left/Right or Tab: choose  Enter: confirm  Esc: return"
            if confirming
            else "Enter: review execute options  Up/Down, PgUp/PgDn: scroll"
        )
        page_top = 3
        page_height = max(1, height - 5)
    else:
        _write(
            screen,
            0,
            0,
            "MAN PAGE | c: generate command | Up/Down, PgUp/PgDn: scroll",
            width - 1,
            attributes["header"],
        )
        instructions = "Press c to build a command; q or Esc closes the page."
        page_top = 2
        page_height = max(1, height - 4)

    _write(screen, 1, 0, instructions, width - 1, attributes["header"])
    max_scroll = max(0, len(lines) - page_height)
    scroll = min(max(scroll, 0), max_scroll)
    for row, line in enumerate(lines[scroll : scroll + page_height]):
        _write(screen, page_top + row, 0, line, width - 1)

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
        _write(screen, height - 2, 0, status, width - 1, attributes["status"])
    footer = (
        "Esc: return to page  Left/Right: edit  Ctrl+U: clear"
        if command_mode
        else "q or Esc: close page"
    )
    _write(screen, height - 1, 0, footer, width - 1, attributes["header"])
    screen.refresh()
    return scroll, page_height


def _page_screen(screen, lines: list[str], curses) -> Optional[list[str]]:
    screen.keypad(True)
    attributes = {
        "header": curses.A_BOLD,
        "entry": curses.A_REVERSE | curses.A_BOLD,
        "selected": curses.A_REVERSE | curses.A_BOLD,
        "status": curses.A_BOLD,
    }
    command: list[str] = []
    cursor = 0
    scroll = 0
    status = "Press c to build a command."
    command_mode = False
    confirming = False
    selected_option = 0
    try:
        curses.curs_set(0)
    except curses.error:
        pass

    while True:
        scroll, page_height = _draw(
            screen,
            lines,
            command,
            cursor,
            scroll,
            status,
            command_mode,
            confirming,
            selected_option,
            attributes,
        )
        key = screen.get_wch()

        if confirming:
            if key in ("\x1b",):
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

        if not command_mode:
            if key in ("\x1b", "q"):
                return None
            if key in ("c", "C"):
                command_mode = True
                status = "Type a command, then press Enter to choose Execute or Cancel."
                try:
                    curses.curs_set(1)
                except curses.error:
                    pass
            elif key == getattr(curses, "KEY_UP", -1):
                scroll = max(0, scroll - 1)
            elif key == getattr(curses, "KEY_DOWN", -1):
                scroll = min(max(0, len(lines) - page_height), scroll + 1)
            elif key == getattr(curses, "KEY_PPAGE", -1):
                scroll = max(0, scroll - page_height)
            elif key == getattr(curses, "KEY_NPAGE", -1):
                scroll = min(max(0, len(lines) - page_height), scroll + page_height)
            continue

        if key == "\x1b":
            command_mode = False
            status = "Press c to build a command."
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
            scroll = min(max(0, len(lines) - page_height), scroll + 1)
        elif key == getattr(curses, "KEY_PPAGE", -1):
            scroll = max(0, scroll - page_height)
        elif key == getattr(curses, "KEY_NPAGE", -1):
            scroll = min(max(0, len(lines) - page_height), scroll + page_height)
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


def view_page(page: str) -> Optional[list[str]]:
    """View a page and return a command selected from its command builder."""
    try:
        import curses
    except ImportError as exc:
        raise CommandViewerError(
            "interactive page viewing requires Python curses support"
        ) from exc
    try:
        return curses.wrapper(_page_screen, page.splitlines(), curses)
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
