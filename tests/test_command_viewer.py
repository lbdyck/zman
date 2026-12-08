import unittest
from types import SimpleNamespace
from unittest.mock import patch

from zman.command_viewer import (
    CommandViewerError,
    _next_match,
    _open_link,
    _page_document,
    _page_screen,
    _PageLink,
    _search_matches,
    parse_command,
)


class FakeScreen:
    def __init__(self, keys, height=8):
        self.keys = iter(keys)
        self.height = height
        self.frames = []
        self.attribute_frames = []
        self.current = {}
        self.current_attributes = {}

    def keypad(self, _enabled):
        pass

    def erase(self):
        self.current = {}
        self.current_attributes = {}

    def addnstr(self, row, column, text, width, attribute=0):
        self.current[(row, column)] = text[:width]
        self.current_attributes[(row, column)] = attribute

    def move(self, _row, _column):
        pass

    def refresh(self):
        self.frames.append(dict(self.current))
        self.attribute_frames.append(dict(self.current_attributes))

    def getmaxyx(self):
        return self.height, 80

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
    def test_page_sections_and_definition_terms_use_man_like_emphasis(self):
        screen = FakeScreen(["q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        page = _page_document("OPTIONS\n\n--help\n    Show help.\n", "sample")

        _page_screen(screen, page, None, curses)

        attributes = screen.attribute_frames[0]
        self.assertEqual(screen.frames[0][(0, 0)], "TABLE OF CONTENTS [+]")
        self.assertEqual(attributes[(0, 0)], curses.A_BOLD | curses.A_UNDERLINE)
        self.assertEqual(attributes[(2, 0)], curses.A_BOLD | curses.A_UNDERLINE)
        self.assertEqual(attributes[(4, 0)], curses.A_BOLD)

    def test_footer_uses_colors_when_terminal_supports_them(self):
        screen = FakeScreen(["q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            COLOR_BLACK=0,
            COLOR_BLUE=4,
            COLOR_CYAN=6,
            COLOR_GREEN=2,
            COLOR_YELLOW=3,
            COLOR_WHITE=7,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            error=RuntimeError,
            has_colors=lambda: True,
            start_color=lambda: None,
            init_pair=lambda *_args: None,
            color_pair=lambda pair: pair * 16,
            curs_set=lambda _visibility: None,
        )

        _page_screen(screen, _page_document("page text", "sample"), None, curses)

        line_attributes = screen.attribute_frames[0]
        self.assertEqual(screen.frames[0].get((0, 0)), "page text")
        self.assertIn("F1 tutorial", screen.frames[0].get((7, 0), ""))
        self.assertEqual(line_attributes[(7, 0)], (7 * 16) | curses.A_BOLD)

    def test_name_sections_and_option_labels_use_distinct_colors(self):
        screen = FakeScreen(["q"], height=14)
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            COLOR_BLACK=0,
            COLOR_BLUE=4,
            COLOR_CYAN=6,
            COLOR_GREEN=2,
            COLOR_PAIRS=64,
            COLOR_YELLOW=3,
            COLOR_WHITE=7,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            error=RuntimeError,
            has_colors=lambda: True,
            start_color=lambda: None,
            init_pair=lambda *_args: None,
            color_pair=lambda pair: pair * 16,
            curs_set=lambda _visibility: None,
        )
        page = _page_document(
            "NAME\nsample - a useful command\n\n"
            "ALL OPTIONS\n\n--help\n    Show help.\n",
            "sample",
            toc_expanded=True,
        )

        _page_screen(screen, page, None, curses)

        attributes = screen.attribute_frames[0]
        self.assertEqual(
            attributes[(0, 0)],
            (9 * 16) | curses.A_BOLD | curses.A_UNDERLINE,
        )
        self.assertEqual(
            attributes[(1, 0)],
            (8 * 16) | curses.A_BOLD,
        )
        self.assertEqual(
            attributes[(3, 0)],
            (9 * 16) | curses.A_BOLD | curses.A_UNDERLINE,
        )
        self.assertEqual(attributes[(9, 0)], (10 * 16) | curses.A_BOLD)
        self.assertEqual(
            attributes[(7, 0)],
            (9 * 16) | curses.A_BOLD | curses.A_UNDERLINE,
        )

    def test_command_names_are_colorized_in_command_sections(self):
        screen = FakeScreen(["q"], height=13)
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            COLOR_BLACK=0,
            COLOR_BLUE=4,
            COLOR_CYAN=6,
            COLOR_GREEN=2,
            COLOR_PAIRS=64,
            COLOR_YELLOW=3,
            COLOR_WHITE=7,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            error=RuntimeError,
            has_colors=lambda: True,
            start_color=lambda: None,
            init_pair=lambda *_args: None,
            color_pair=lambda pair: pair * 16,
            curs_set=lambda _visibility: None,
        )
        page = _page_document(
            "MAIN PORCELAIN COMMANDS\n"
            "git-add(1)\n"
            "    Add file contents to the index.\n"
            "\n"
            "COMMAND:\n"
            "    alt  manage alternate versions\n"
            "    audit  (beta) report known issues\n",
            "zopen",
            toc_expanded=True,
        )

        _page_screen(screen, page, None, curses)

        attributes = screen.attribute_frames[0]
        self.assertIn((5, 0, 10), page.command_spans)
        self.assertEqual(
            attributes[(5, 0)],
            (8 * 16) | curses.A_BOLD | curses.A_UNDERLINE,
        )
        self.assertEqual(attributes[(9, 4)], (8 * 16) | curses.A_BOLD)
        self.assertEqual(attributes[(10, 4)], (8 * 16) | curses.A_BOLD)
        self.assertIn((9, 4, 7), page.command_spans)

    def test_git_index_command_references_are_colorized_in_catalog_sections(self):
        page = _page_document(
            "SYNCING REPOSITORIES\n"
            "git-daemon(1)\n"
            "    A really simple server for Git repositories.\n"
            "git-fetch-pack(1)\n"
            "    Receive missing objects from another repository.\n"
            "\n"
            "GUIDES\n"
            "giteveryday(7)\n"
            "    A useful guide.\n"
            "\n"
            "FILE FORMATS, PROTOCOLS AND OTHER DEVELOPER INTERFACES\n"
            "gitformat-bundle(5)\n"
            "    The bundle file format.\n",
            "git",
        )

        spans = {
            (line_number, start, end)
            for line_number, start, end in page.command_spans
        }
        for reference in (
            "git-daemon(1)",
            "git-fetch-pack(1)",
            "giteveryday(7)",
            "gitformat-bundle(5)",
        ):
            line_number = page.lines.index(reference)
            self.assertIn(
                (line_number, 0, len(reference)),
                spans,
            )

    def test_ls_options_outside_options_section_are_option_labels(self):
        page = _page_document(
            "DESCRIPTION\n"
            "-a, --all\n"
            "    do not ignore entries starting with .\n"
            "-A, --almost-all\n"
            "    do not list . and ..\n"
            "--author\n"
            "    with -l, print the author of each file\n"
            "-b, --escape\n"
            "    print C-style escapes\n"
            "-C\n"
            "    list entries by columns\n"
            "-f\n"
            "    do not sort, enable -aU\n",
            "ls",
        )

        for option_line in (
            "-a, --all",
            "-A, --almost-all",
            "--author",
            "-b, --escape",
            "-C",
            "-f",
        ):
            self.assertIn(page.lines.index(option_line), page.option_lines)

    def test_git_and_python_command_line_options_are_option_labels(self):
        page = _page_document(
            "OPTIONS\n"
            "  --git-dir=<path>\n"
            "      Set the repository directory.\n"
            "COMMAND LINE OPTIONS\n"
            "    -B\n"
            "        Do not write .pyc files.\n",
            "sample",
        )
        lines = {index: page.lines[index] for index in page.option_lines}

        self.assertIn("  --git-dir=<path>", lines.values())
        self.assertIn("    -B", lines.values())

    def test_git_dir_option_color_is_not_overridden_by_git_section_link(self):
        screen = FakeScreen(["q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            COLOR_BLACK=0,
            COLOR_BLUE=4,
            COLOR_CYAN=6,
            COLOR_GREEN=2,
            COLOR_PAIRS=64,
            COLOR_YELLOW=3,
            COLOR_WHITE=7,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            error=RuntimeError,
            has_colors=lambda: True,
            start_color=lambda: None,
            init_pair=lambda *_args: None,
            color_pair=lambda pair: pair * 16,
            curs_set=lambda _visibility: None,
        )
        page = _page_document(
            "OPTIONS\n"
            "--git-dir=<path>\n"
            "    Set the repository directory.\n"
            "GIT\n"
            "Git-specific documentation.\n",
            "git",
        )
        option_line = page.lines.index("--git-dir=<path>")

        _page_screen(screen, page, None, curses)

        self.assertIn(option_line, page.option_lines)
        self.assertFalse(
            any(
                link.kind == "section" and link.line == option_line
                for link in page.links
            )
        )
        self.assertEqual(
            screen.attribute_frames[0][(option_line, 0)],
            (10 * 16) | curses.A_BOLD,
        )

    def test_python_environment_variables_are_not_section_headings(self):
        page = _page_document(
            "ENVIRONMENT VARIABLES\n"
            "    PYTHONHOME\n"
            "        Change the location of the standard libraries.\n"
            "    PYTHONSAFEPATH\n"
            "        Do not prepend a potentially unsafe path.\n",
            "python",
        )

        self.assertEqual(
            [heading for heading, _line in page.sections],
            ["ENVIRONMENT VARIABLES"],
        )
        self.assertIn("    PYTHONHOME", page.lines)
        self.assertIn("    PYTHONSAFEPATH", page.lines)

    def test_command_field_stays_visible_while_page_scrolls(self):
        keys = [ord("c"), "e", "c", "h", "o", 103, "\n", "\n"]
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

        result = _page_screen(
            screen,
            _page_document("\n".join(f"line {index}" for index in range(10)), "sample"),
            None,
            curses,
        )

        self.assertEqual(result, ["echo"])
        self.assertTrue(
            any(frame.get((1, 2)) == "echo" for frame in screen.frames)
        )
        self.assertTrue(
            any(
                frame.get((0, 0), "").startswith("+-- Command")
                for frame in screen.frames
            )
        )
        self.assertTrue(any(frame.get((3, 0)) == "line 0" for frame in screen.frames))
        self.assertTrue(any(frame.get((3, 0)) == "line 1" for frame in screen.frames))

    def test_tab_and_enter_open_manual_page_links_and_history_returns(self):
        screen = FakeScreen(["\t", "\n", "[", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            A_STANDOUT=8,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_END=105,
            KEY_F2=106,
            KEY_HOME=107,
            KEY_LEFT=108,
            KEY_NPAGE=109,
            KEY_PPAGE=110,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        requested = []

        def load_page(name, section):
            requested.append((name, section))
            return "printf(1)", "A linked page"

        _page_screen(
            screen,
            _page_document("See printf(1)", "sample(1)"),
            load_page,
            curses,
        )

        self.assertEqual(requested, [("printf", "1")])
        self.assertTrue(
            any(
                frame.get((6, 0), "").startswith("Opened printf(1)")
                for frame in screen.frames
            )
        )

    def test_f1_opens_two_step_viewer_and_command_tutorial(self):
        screen = FakeScreen([265, 103, 103, 103, 103, 103, "\n", 265, "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            KEY_DOWN=103,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            KEY_ENTER=266,
            KEY_F1=265,
            KEY_RIGHT=267,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )

        _page_screen(screen, _page_document("page text", "sample"), None, curses)

        self.assertTrue(
            any(frame.get((0, 0)) == "Manual page viewing" for frame in screen.frames)
        )
        self.assertTrue(
            any(frame.get((0, 0)) == "Creating and running a command" for frame in screen.frames)
        )
        self.assertTrue(
            any(
                "Section headings return to contents" in line
                for frame in screen.frames
                for (_row, _column), line in frame.items()
            )
        )

    def test_f1_in_command_mode_opens_command_tutorial_and_preserves_input(self):
        screen = FakeScreen(["c", "e", 265, "q", "c", "h", "o", "\n", "\n"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            KEY_BACKSPACE=100,
            KEY_DC=101,
            KEY_ENTER=104,
            KEY_F1=265,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )

        result = _page_screen(
            screen, _page_document("page text", "sample"), None, curses
        )

        self.assertEqual(result, ["echo"])
        self.assertTrue(
            any(
                frame.get((0, 0)) == "Creating and running a command"
                for frame in screen.frames
            )
        )

    def test_search_navigates_matches_and_toc_selects_section(self):
        screen = FakeScreen(["/", "f", "o", "o", "\n", "n", "t", 103, "\n", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            A_STANDOUT=8,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_END=105,
            KEY_F2=106,
            KEY_HOME=107,
            KEY_LEFT=108,
            KEY_NPAGE=109,
            KEY_PPAGE=110,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        page = _page_document("NAME\nfoo\nSYNOPSIS\nfoo\n", "sample")

        _page_screen(screen, page, None, curses)

        self.assertTrue(
            any(
                frame.get((6, 0), "").startswith("Search: foo")
                for frame in screen.frames
            )
        )
        self.assertTrue(
            any(
                frame.get((6, 0), "").startswith("Section: SYNOPSIS")
                for frame in screen.frames
            )
        )


class PageNavigationTests(unittest.TestCase):
    def test_arrow_keys_move_between_links_and_enter_opens_selected_link(self):
        screen = FakeScreen(["\t", 103, "\n", "q", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_LEFT=108,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        requested = []

        def load_page(name, section):
            requested.append((name, section))
            return "git-add(1)", "Opened Git add manual"

        page = _page_document(
            "Read printf(1).\nThen read git-add(1).\n",
            "git",
        )

        _page_screen(screen, page, load_page, curses)

        self.assertEqual(requested, [("git-add", "1")])

    def test_arrow_keys_can_reach_manpage_link_outside_table_of_contents(self):
        page = _page_document(
            "MAIN PORCELAIN COMMANDS\n"
            "git-add(1)\n"
            "Add file contents to the index.\n",
            "git",
        )
        man_link_index = next(
            index
            for index, link in enumerate(page.links)
            if link.kind == "man" and link.target == "git-add"
        )
        screen = FakeScreen(["\t", *([103] * man_link_index), "\n", "q", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_LEFT=108,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        requested = []

        def load_page(name, section):
            requested.append((name, section))
            return "git-add(1)", "Opened Git add manual"

        _page_screen(screen, page, load_page, curses)

        self.assertEqual(requested, [("git-add", "1")])

    def test_closing_linked_page_returns_with_originating_link_focused(self):
        screen = FakeScreen(["\t", "\n", "q", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_ENTER=104,
            KEY_LEFT=108,
            KEY_RIGHT=111,
            KEY_UP=112,
            KEY_DOWN=103,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        requested = []

        def load_page(name, section):
            requested.append((name, section))
            return "manual page contents", "git-add(1)"

        page = _page_document("Read git-add(1)", "git")
        git_add_link = next(
            link for link in page.links if link.kind == "man" and link.target == "git-add"
        )

        _page_screen(screen, page, load_page, curses)

        self.assertEqual(requested, [("git-add", "1")])
        self.assertTrue(
            any(
                frame.get((git_add_link.line, git_add_link.start))
                == "git-add(1)"
                and attributes.get((git_add_link.line, git_add_link.start))
                == (curses.A_REVERSE | curses.A_BOLD)
                for frame, attributes in zip(screen.frames, screen.attribute_frames)
            )
        )

    def test_clicking_git_command_reference_opens_its_manpage(self):
        screen = FakeScreen([300, "q", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            BUTTON1_CLICKED=4,
            KEY_MOUSE=300,
            error=RuntimeError,
            mousemask=lambda _mask: None,
            getmouse=lambda: (0, 0, 3, 0, 4),
            curs_set=lambda _visibility: None,
        )
        requested = []

        def load_page(name, section):
            requested.append((name, section))
            return "git-add(1)", "Opened Git add manual"

        page = _page_document(
            "MAIN PORCELAIN COMMANDS\n"
            "git-add(1)\n"
            "Add file contents to the index.\n",
            "git",
        )
        self.assertIn(
            ("man", "git-add", "1"),
            [
                (link.kind, link.target, link.section)
                for link in page.links
            ],
        )

        _page_screen(screen, page, load_page, curses)

        self.assertEqual(requested, [("git-add", "1")])
        self.assertTrue(
            any(
                frame.get((6, 0), "").startswith("Opened git-add(1)")
                for frame in screen.frames
            )
        )

    def test_notoc_option_removes_table_of_contents(self):
        page = _page_document(
            "NAME\nsample\nDESCRIPTION\nA sample page.\n",
            "sample",
            notoc=True,
        )
        self.assertIsNone(page.toc_line)
        self.assertNotIn("TABLE OF CONTENTS [+]", page.lines)
        self.assertFalse(any(link.kind in {"toc", "toc-toggle"} for link in page.links))

    def test_finds_manual_url_and_email_links(self):
        page = _page_document(
            "Read printf(1), https://example.com/docs, or user@example.com.",
            "sample",
        )
        self.assertEqual(
            [(link.kind, link.target) for link in page.links],
            [
                ("man", "printf"),
                ("url", "https://example.com/docs"),
                ("email", "user@example.com"),
            ],
        )

    def test_incremental_search_moves_between_matches(self):
        lines = ["First foo", "second FOO", "last"]
        matches = _search_matches(lines, "foo")
        self.assertEqual(matches, [(0, 6), (1, 7)])
        self.assertEqual(_next_match(matches, None, 1), (0, 6))
        self.assertEqual(_next_match(matches, (0, 6), 1), (1, 7))
        self.assertEqual(_next_match(matches, (0, 6), -1), (1, 7))

    def test_searching_for_manpage_reference_focuses_it_for_enter(self):
        screen = FakeScreen(["/", *"git-add", "\n", "\n", "q", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_LEFT=108,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        requested = []

        def load_page(name, section):
            requested.append((name, section))
            return "manual page contents", "git-add(1)"

        page = _page_document(
            "MAIN PORCELAIN COMMANDS\n"
            "git-add(1)\n"
            "Add file contents to the index.\n",
            "git",
        )

        _page_screen(screen, page, load_page, curses)

        self.assertEqual(requested, [("git-add", "1")])

    def test_table_of_contents_headings_are_in_page_links(self):
        page = _page_document(
            "NAME\nSee the DESCRIPTION.\nDESCRIPTION\n",
            "sample",
            toc_expanded=True,
        )
        self.assertEqual(page.lines[0], "NAME")
        self.assertEqual(page.lines[page.toc_line], "TABLE OF CONTENTS [-]")
        self.assertIn(
            ("section", "DESCRIPTION"),
            [(link.kind, link.target) for link in page.links],
        )
        self.assertIn(
            ("toc", "contents"),
            [(link.kind, link.target) for link in page.links],
        )

    def test_git_status_table_rows_are_not_added_to_contents(self):
        page = _page_document(
            "NAME\n"
            "git-status - show the working tree status\n"
            "\n"
            "SYNOPSIS\n"
            "git status\n"
            "\n"
            "DESCRIPTION\n"
            "Show the working tree status.\n"
            "\n"
            "OPTIONS\n"
            "Options are accepted.\n"
            "\n"
            "OUTPUT\n"
            "The status is displayed.\n"
            "\n"
            "SHORT FORMAT\n"
            "T{ X\n"
            "T} T{\n"
            "[AMD]\n"
            "T} T{\n"
            "[ MTD]\n"
            "T}\n",
            "git-status",
            toc_expanded=True,
        )

        self.assertEqual(
            [heading for heading, _line in page.sections],
            ["NAME", "SYNOPSIS", "DESCRIPTION", "OPTIONS", "OUTPUT", "SHORT FORMAT"],
        )
        toc_entries = page.lines[
            page.toc_line + 1 : page.toc_line + 1 + len(page.sections)
        ]
        self.assertEqual(
            toc_entries,
            [
                "  NAME",
                "  SYNOPSIS",
                "  DESCRIPTION",
                "  OPTIONS",
                "  OUTPUT",
                "  SHORT FORMAT",
            ],
        )

    def test_section_heading_link_returns_to_table_of_contents(self):
        screen = FakeScreen(["\t", "\n", "\t", "\t", "\t", "\n", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        page = _page_document("NAME\nsample\nOPTIONS\n--help\n", "sample")

        _page_screen(screen, page, None, curses)

        self.assertTrue(
            any(
                frame.get((6, 0), "").startswith("Table of contents")
                for frame in screen.frames
            )
        )

    def test_section_selection_keeps_link_navigation_in_section(self):
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_LEFT=108,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        text = (
            "OPTIONS\n--help\n"
            "MAIN PORCELAIN COMMANDS\n"
            "git-add(1)\n"
            "Add file contents to the index.\n"
        )
        initial_page = _page_document(text, "git")
        expanded_page = _page_document(text, "git", toc_expanded=True)
        command_section_index = next(
            index
            for index, link in enumerate(expanded_page.links)
            if link.kind == "section" and link.target == "MAIN PORCELAIN COMMANDS"
        )

        for navigation_key in (curses.KEY_DOWN, "\t"):
            with self.subTest(navigation_key=navigation_key):
                requested = []
                screen = FakeScreen(
                    [
                        "\t",
                        "\n",
                        *([curses.KEY_DOWN] * command_section_index),
                        "\n",
                        navigation_key,
                        "\n",
                        "q",
                        "q",
                    ]
                )

                def load_page(name, section, requested=requested):
                    requested.append((name, section))
                    return "git-add(1)", "Opened Git add manual"

                _page_screen(screen, initial_page, load_page, curses)

                self.assertEqual(requested, [("git-add", "1")])

    def test_expanded_table_of_contents_keeps_title_focused_for_arrow_navigation(self):
        screen = FakeScreen(["\t", "\t", "\n", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_DOWN=103,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        page = _page_document("NAME\nsample\nOPTIONS\n--help\n", "sample")

        _page_screen(screen, page, None, curses)

        self.assertTrue(
            any(
                frame.get((page.toc_line, 0)) == "TABLE OF CONTENTS [+]"
                and frame.get((6, 0), "").startswith("toc-toggle: expand")
                for frame in screen.frames
            )
        )
        self.assertTrue(
            any(frame.get((0, 0)) == "TABLE OF CONTENTS [-]" for frame in screen.frames)
        )
        self.assertTrue(
            any(
                frame.get((0, 0)) == "TABLE OF CONTENTS [-]"
                and attributes.get((0, 0), 0) & curses.A_REVERSE
                for frame, attributes in zip(screen.frames, screen.attribute_frames)
            )
        )
        self.assertTrue(
            any(frame.get((2, 0)) == "  OPTIONS" for frame in screen.frames)
        )
    def test_arrow_keys_move_through_expanded_table_of_contents(self):
        screen = FakeScreen(["\t", "\n", 103, 103, "\n", "q"])
        curses = SimpleNamespace(
            A_BOLD=1,
            A_REVERSE=2,
            A_UNDERLINE=4,
            KEY_BACKSPACE=100,
            KEY_BTAB=101,
            KEY_DC=102,
            KEY_DOWN=103,
            KEY_ENTER=104,
            KEY_LEFT=108,
            KEY_RIGHT=111,
            KEY_UP=112,
            error=RuntimeError,
            curs_set=lambda _visibility: None,
        )
        page = _page_document(
            "OPTIONS\n--help\nDESCRIPTION\nA sample page.\n",
            "sample",
        )

        _page_screen(screen, page, None, curses)

        description_line = next(
            line for heading, line in page.sections if heading == "DESCRIPTION"
        )
        description_link = next(
            link
            for link in page.links
            if link.kind == "toc" and link.line == description_line
        )
        self.assertTrue(
            any(
                frame.get((row, 0)) == "DESCRIPTION"
                and attributes.get((row, description_link.start), 0) & curses.A_REVERSE
                for row in range(screen.height)
                for frame, attributes in zip(screen.frames, screen.attribute_frames)
            )
        )

    def test_section_heading_is_not_overridden_by_overlapping_heading_link(self):
        page = _page_document("PROTOCOLS\nFTP(S)\nFTP\n", "curl(1)")
        heading_line = next(line for heading, line in page.sections if heading == "FTP(S)")

        self.assertFalse(
            any(
                link.kind == "section" and link.line == heading_line
                for link in page.links
            )
        )

    def test_http_protocol_heading_is_not_confused_with_a_url(self):
        page = _page_document(
            "PROTOCOLS\nHTTP(S)\nMQTT\nHTTPS://EXAMPLE.INVALID\n",
            "curl(1)",
        )

        headings = [heading for heading, _line in page.sections]
        self.assertIn("HTTP(S)", headings)
        self.assertIn("MQTT", headings)
        self.assertNotIn("HTTPS://EXAMPLE.INVALID", headings)


class OpenLinkTests(unittest.TestCase):
    def test_http_and_mailto_links_are_opened(self):
        for kind, target in (
            ("url", "https://example.invalid/page"),
            ("email", "someone@example.invalid"),
        ):
            with self.subTest(kind=kind):
                link = _PageLink(0, 0, len(target), kind, target)
                with patch(
                    "zman.command_viewer.webbrowser.open", return_value=True
                ) as opener:
                    page, status = _open_link(link, None)

                self.assertIsNone(page)
                self.assertEqual(status, f"Opened {target}")
                opener.assert_called_once()

    def test_unsupported_url_schemes_are_refused(self):
        for target in ("file:///etc/passwd", "javascript:alert(1)", "ftp://host/x"):
            with self.subTest(target=target):
                link = _PageLink(0, 0, len(target), "url", target)
                with patch("zman.command_viewer.webbrowser.open") as opener:
                    page, status = _open_link(link, None)

                self.assertIsNone(page)
                self.assertIn("Refusing", status)
                opener.assert_not_called()

    def test_local_path_links_are_reported_but_not_opened(self):
        link = _PageLink(0, 0, 8, "file", "/tmp/foo")
        with patch("zman.command_viewer.webbrowser.open") as opener:
            page, status = _open_link(link, None)

        self.assertIsNone(page)
        self.assertIn("/tmp/foo", status)
        self.assertIn("not opened", status)
        opener.assert_not_called()

if __name__ == "__main__":
    unittest.main()
