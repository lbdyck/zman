import sys
import unittest
from unittest.mock import patch

from zman.selection import (
    ManPage,
    SelectionError,
    _draw,
    _find_match,
    filter_pages,
    parse_apropos_output,
    rank_pages,
    select_page,
)


class ParseAproposTests(unittest.TestCase):
    def test_parses_entries_and_uses_first_alias(self):
        pages = parse_apropos_output(
            "printf, fprintf (1) - format and print data\n"
            "printf (3) - formatted output routine\n"
            "not a man-k result\n"
        )

        self.assertEqual(
            pages,
            [
                ManPage("printf", "1", "format and print data"),
                ManPage("printf", "3", "formatted output routine"),
            ],
        )

    def test_filter_is_case_insensitive_and_matches_description(self):
        pages = [
            ManPage("printf", "1", "format and print data"),
            ManPage("read", "2", "read from a file"),
        ]

        self.assertEqual(filter_pages(pages, "PRINT"), [pages[0]])

    def test_filter_can_match_whole_words(self):
        pages = [
            ManPage("read", "1", "read from a file"),
            ManPage("readme", "1", "documentation"),
            ManPage("thread", "3", "thread support"),
        ]

        self.assertEqual(
            filter_pages(pages, "read", whole_word=True),
            [pages[0]],
        )

    def test_filter_and_rank_use_local_page_content(self):
        body_match = ManPage(
            "guide",
            "1",
            "general guide",
            search_text="DESCRIPTION distributed storage",
        )
        exact_name = ManPage(
            "distributed",
            "1",
            "storage utility",
            search_text="DESCRIPTION utility",
        )

        self.assertEqual(filter_pages([body_match], "storage"), [body_match])
        self.assertEqual(
            rank_pages([body_match, exact_name], "distributed"),
            [exact_name, body_match],
        )

    def test_find_cycles_to_a_matching_page(self):
        pages = [
            ManPage("printf", "1", "format and print data"),
            ManPage("read", "2", "read from a file"),
        ]

        self.assertEqual(_find_match(pages, "FILE", -1, 1), 1)
        self.assertIsNone(_find_match(pages, "missing", 0, 1))


class _FakeWindow:
    def __init__(self, keys=()):
        self.keys = list(keys)

    def attron(self, _attribute):
        pass

    def attroff(self, _attribute):
        pass

    def box(self):
        pass

    def addnstr(self, *_args):
        pass

    def refresh(self):
        pass

    def get_wch(self):
        return self.keys.pop(0)


class _FakeScreen(_FakeWindow):
    def __init__(self, keys):
        super().__init__(keys)
        self.writes = []
        self.new_window = None

    def keypad(self, _enabled):
        pass

    def getmaxyx(self):
        return 24, 80

    def erase(self):
        pass

    def addnstr(self, y, x, text, count, attribute=0):
        self.writes.append((y, x, text[:count], attribute))

    def move(self, _y, _x):
        pass

    def newwin(self, height, width, top, left):
        self.new_window = _FakeWindow([" "])
        return self.new_window


class _FakeCurses:
    class error(Exception):
        pass

    A_BOLD = 1
    A_REVERSE = 2
    A_UNDERLINE = 4
    COLOR_BLACK = 0
    COLOR_CYAN = 6
    COLOR_YELLOW = 3
    COLOR_WHITE = 7
    COLOR_GREEN = 2
    COLOR_MAGENTA = 5
    KEY_F1 = 265
    KEY_ENTER = 343
    KEY_BACKSPACE = 263
    KEY_UP = 259
    KEY_DOWN = 258
    KEY_PPAGE = 339
    KEY_NPAGE = 338

    def __init__(self):
        self.screen = _FakeScreen([self.KEY_F1, "\n"])
        self.initialized_pairs = []

    def wrapper(self, function, *args):
        return function(self.screen, *args)

    def has_colors(self):
        return True

    def start_color(self):
        pass

    def use_default_colors(self):
        pass

    def init_pair(self, pair, foreground, background):
        self.initialized_pairs.append((pair, foreground, background))

    def color_pair(self, pair):
        return pair << 8

    def newwin(self, height, width, top, left):
        return self.screen.newwin(height, width, top, left)


class SelectionScreenTests(unittest.TestCase):
    def test_filter_displays_only_matching_pages(self):
        pages = [
            ManPage("printf", "1", "format and print data"),
            ManPage("read", "2", "read from a file"),
        ]
        screen = _FakeScreen([])

        visible, _ = _draw(
            screen,
            pages,
            ".",
            "PRINT",
            "",
            0,
            0,
            "",
            {name: 0 for name in ("header", "prompt", "status", "selected")},
        )

        self.assertEqual(visible, [pages[0]])
        displayed_rows = [
            text for row, _x, text, _attribute in screen.writes if row == 2
        ]
        self.assertEqual(displayed_rows, ["> printf(1) - format and print data"])

    def test_f1_opens_tutorial_and_color_pairs_are_initialized(self):
        curses = _FakeCurses()
        page = ManPage("printf", "1", "format and print data")
        with patch.dict(sys.modules, {"curses": curses}):
            selected = select_page([page], ".")

        self.assertEqual(selected, page)
        self.assertIsNotNone(curses.screen.new_window)
        self.assertEqual(len(curses.initialized_pairs), 5)

    def test_selection_reports_missing_curses_support(self):
        with patch.dict(sys.modules, {"curses": None}):
            with self.assertRaisesRegex(SelectionError, "requires Python curses"):
                select_page([ManPage("printf", "1", "format")], ".")


if __name__ == "__main__":
    unittest.main()
