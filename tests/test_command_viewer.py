import unittest
from types import SimpleNamespace

from zman.command_viewer import CommandViewerError, _command_screen, parse_command


class FakeScreen:
    def __init__(self, keys):
        self.keys = iter(keys)
        self.frames = []
        self.current = {}

    def keypad(self, _enabled):
        pass

    def erase(self):
        self.current = {}

    def addnstr(self, row, column, text, width, _attribute=0):
        self.current[(row, column)] = text[:width]

    def move(self, _row, _column):
        pass

    def refresh(self):
        self.frames.append(dict(self.current))

    def getmaxyx(self):
        return 8, 80

    def get_wch(self):
        return next(self.keys)


class ParseCommandTests(unittest.TestCase):
    def test_preserves_quoted_arguments(self):
        self.assertEqual(
            parse_command('printf "%s\\n" "hello world"'),
            ["printf", "%s\\n", "hello world"],
        )

    def test_rejects_empty_or_unclosed_command(self):
        for command in ("", "  ", "echo 'unfinished"):
            with self.subTest(command=command):
                with self.assertRaises(CommandViewerError):
                    parse_command(command)


class CommandScreenTests(unittest.TestCase):
    def test_command_field_stays_visible_while_page_scrolls(self):
        keys = ["e", "c", "h", "o", 103, "\n", "\n"]
        screen = FakeScreen(keys)
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_END=105,
            KEY_HOME=106,
            KEY_LEFT=107,
            KEY_NPAGE=108,
            KEY_PPAGE=109,
            KEY_RIGHT=110,
            KEY_UP=111,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )

        result = _command_screen(
            screen, [f"line {index}" for index in range(10)], curses
        )

        self.assertEqual(result, ["echo"])
        self.assertTrue(
            any(frame.get((0, 9)) == "echo" for frame in screen.frames)
        )
        self.assertTrue(any(frame.get((3, 0)) == "line 0" for frame in screen.frames))
        self.assertTrue(any(frame.get((3, 0)) == "line 1" for frame in screen.frames))


if __name__ == "__main__":
    unittest.main()
