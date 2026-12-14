import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zman import __version__
from zman.selection import ManPage
from zman.zmanp import (
    _apropos_commands,
    _extract_flags,
    _is_line_mode_terminal,
    _load_apropos_pages,
    _local_apropos_pages,
    _name_snippet,
    _page_description,
    _read_page_with_zotman,
    find_page,
    main,
)


class FindPageTests(unittest.TestCase):
    def test_manpath_adds_configured_roots_to_standard_roots(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            configured = root / "configured" / "man1"
            configured.mkdir(parents=True)
            (configured / "configured.1").write_text(
                ".TH CONFIGURED 1\n", encoding="utf-8"
            )

            with patch(
                "zman.zmanp._DEFAULT_MANPATH",
                (str(root / "standard"),),
            ):
                standard = root / "standard" / "man1"
                standard.mkdir(parents=True)
                (standard / "standard.1").write_text(
                    ".TH STANDARD 1\n", encoding="utf-8"
                )
                env = {"MANPATH": str(root / "configured")}
                self.assertEqual(
                    find_page("configured", None, env),
                    configured / "configured.1",
                )
                self.assertEqual(
                    find_page("standard", None, env),
                    standard / "standard.1",
                )

    def test_finds_page_in_manpath_and_section(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man3 = Path(temporary_directory) / "man3"
            man1.mkdir()
            man3.mkdir()
            page1 = man1 / "sample.1"
            page3 = man3 / "sample.3"
            page1.write_text("section one", encoding="utf-8")
            page3.write_text("section three", encoding="utf-8")

            env = {"MANPATH": temporary_directory}
            self.assertEqual(find_page("sample", "3", env), page3)
            self.assertEqual(find_page("sample", None, env), page1)

    def test_expands_locale_placeholder_in_manpath(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            man1 = root / "C" / "man1"
            man1.mkdir(parents=True)
            page = man1 / "printf.1"
            page.write_text(".TH PRINTF 1\n", encoding="utf-8")

            env = {
                "MANPATH": str(root / "%L"),
                "LC_ALL": "C.UTF-8",
            }

            self.assertEqual(find_page("printf", None, env), page)

    def test_page_name_prefers_manpath_over_same_named_working_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            working_directory = root / "work"
            man1 = root / "man" / "man1"
            working_directory.mkdir()
            man1.mkdir(parents=True)
            local_file = working_directory / "zman"
            manual_page = man1 / "zman.1"
            local_file.write_text("#!/bin/sh\n", encoding="utf-8")
            manual_page.write_text(".TH ZMAN 1\n", encoding="utf-8")
            original_directory = Path.cwd()

            try:
                os.chdir(working_directory)
                env = {"MANPATH": str(root / "man")}
                self.assertEqual(find_page("zman", None, env), manual_page)
                self.assertEqual(find_page("./zman", None, env), Path("zman"))
            finally:
                os.chdir(original_directory)

    def test_dot_prefixed_explicit_page_path_is_resolved(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            page = root / ".profile.1"
            page.write_text(".TH PROFILE 1\n", encoding="utf-8")
            original_directory = Path.cwd()

            try:
                os.chdir(root)
                self.assertEqual(find_page(".profile.1", None, {}), Path(".profile.1"))
            finally:
                os.chdir(original_directory)

    def test_finds_installed_and_sibling_manpages_without_manpath(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "zopen" / "usr" / "local"
            package = prefix / "lib" / "zman" / "zman"
            installed_man1 = prefix / "share" / "man" / "man1"
            sibling_man1 = prefix.parent / "share" / "man" / "man1"
            package.mkdir(parents=True)
            installed_man1.mkdir(parents=True)
            sibling_man1.mkdir(parents=True)
            module = package / "zmanp.py"
            module.touch()
            zman_page = installed_man1 / "zman.1"
            printf_page = sibling_man1 / "printf.1"
            zman_page.write_text(".TH ZMAN 1\n", encoding="utf-8")
            printf_page.write_text(".TH PRINTF 1\n", encoding="utf-8")

            with patch("zman.zmanp.__file__", str(module)):
                self.assertEqual(find_page("zman", None, {}), zman_page)
                self.assertEqual(find_page("printf", None, {}), printf_page)

    def test_uses_man_database_to_find_page_outside_scanned_roots(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            page = Path(temporary_directory) / "printf.1.gz"
            page.touch()
            with patch("zman.zmanp._man_directories", return_value=[]):
                with patch("zman.zmanp._find_external_man", return_value="/usr/bin/man"):
                    with patch("zman.zmanp.subprocess.run") as run:
                        run.return_value = subprocess.CompletedProcess(
                            ["/usr/bin/man", "-w", "printf"],
                            0,
                            stdout=f"{page}\n",
                            stderr="",
                        )
                        self.assertEqual(find_page("printf", None, {}), page)

            run.assert_called_once()
            self.assertEqual(
                run.call_args.args[0], ["/usr/bin/man", "-w", "printf"]
            )
            self.assertEqual(run.call_args.kwargs["errors"], "replace")
            self.assertGreater(run.call_args.kwargs["timeout"], 0)

    def test_ignores_unrelated_page_path_returned_by_man(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            unrelated_page = Path(temporary_directory) / "bpxa5mst.stfpt"
            unrelated_page.touch()
            result = subprocess.CompletedProcess(
                ["/usr/bin/man", "-w", "ls"],
                0,
                stdout=f"{unrelated_page}\n",
                stderr="",
            )
            stderr = io.StringIO()
            with patch("zman.zmanp._man_directories", return_value=[]):
                with patch("zman.zmanp._find_external_man", return_value="/usr/bin/man"):
                    with patch("zman.zmanp.subprocess.run", return_value=result):
                        with contextlib.redirect_stderr(stderr):
                            self.assertIsNone(find_page("ls", None, {}))

        self.assertEqual(stderr.getvalue(), "")

    def test_finds_compressed_page_by_name_without_listing_directory(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            page = man1 / "sample.1.gz"
            page.write_bytes(b"")

            original_iterdir = Path.iterdir

            def guarded_iterdir(path):
                if path == man1:
                    raise AssertionError("man1 should not be listed")
                return original_iterdir(path)

            with patch.object(Path, "iterdir", guarded_iterdir):
                with patch("zman.zmanp._find_page_with_man", return_value=None):
                    found = find_page("sample", "1", {"MANPATH": temporary_directory})

        self.assertEqual(found, page)

    def test_finds_page_in_extended_section_directory_by_scanning(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1p = Path(temporary_directory) / "man1p"
            man1p.mkdir()
            page = man1p / "sample.1p"
            page.write_text(".TH SAMPLE 1P\n", encoding="utf-8")

            found = find_page("sample", None, {"MANPATH": temporary_directory})

        self.assertEqual(found, page)

    def test_section_filter_skips_other_section_directories(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(".TH SAMPLE 1\n", encoding="utf-8")

            with patch("zman.zmanp._find_page_with_man", return_value=None):
                found = find_page("sample", "3", {"MANPATH": temporary_directory})

        self.assertIsNone(found)


class HelperTests(unittest.TestCase):
    def test_extract_flags_removes_global_options(self):
        self.assertEqual(
            _extract_flags(["--plain", "-ntc", "1", "printf"]),
            (True, True, ["1", "printf"]),
        )
        self.assertEqual(_extract_flags(["printf"]), (False, False, ["printf"]))
        self.assertEqual(
            _extract_flags(["--notoc", "-k", "x"]), (False, True, ["-k", "x"])
        )

    def test_non_terminal_stdio_selects_line_mode(self):
        with patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            with patch("zman.zmanp._stdio_is_terminal", return_value=False):
                self.assertTrue(_is_line_mode_terminal())
            with patch("zman.zmanp._stdio_is_terminal", return_value=True):
                self.assertFalse(_is_line_mode_terminal())

    def test_piped_output_prints_page_instead_of_starting_curses(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - piped\n", encoding="utf-8"
            )
            stdout = io.StringIO()
            with patch.dict(
                os.environ, {"MANPATH": temporary_directory, "TERM": "xterm"}
            ):
                with patch("zman.zmanp._stdio_is_terminal", return_value=False):
                    with patch("zman.zmanp.view_page") as view:
                        with contextlib.redirect_stdout(stdout):
                            result = main(["sample"])

        self.assertEqual(result, 0)
        self.assertIn("sample - piped", stdout.getvalue())
        view.assert_not_called()

    def test_name_snippet_stops_at_next_section(self):
        text = ".TH X 1\n.SH NAME\nx \\- thing\n.SH SYNOPSIS\nx [opts]\n"

        self.assertEqual(_name_snippet(text), ".TH X 1\n.SH NAME\nx \\- thing\n")
        self.assertIs(_name_snippet("plain text page"), "plain text page")

    def test_page_description_survives_unsupported_later_section(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            page = Path(temporary_directory) / "x.1"
            page.write_text(
                ".TH X 1\n.SH NAME\nx \\- the thing\n.SH DESCRIPTION\n.custom\n",
                encoding="utf-8",
            )

            self.assertEqual(_page_description(page), "the thing")

    def test_zotman_timeout_is_reported_not_raised(self):
        stderr = io.StringIO()
        with patch("zman.zmanp.shutil.which", return_value="/tools/zotman"):
            with patch(
                "zman.zmanp.subprocess.run",
                side_effect=subprocess.TimeoutExpired(["/tools/zotman"], 60),
            ):
                with contextlib.redirect_stderr(stderr):
                    text = _read_page_with_zotman("printf", None, {})

        self.assertIsNone(text)
        self.assertIn("unable to run zotman", stderr.getvalue())

    def test_apropos_timeout_falls_back_to_local_pages(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "git.1").write_text(
                ".TH GIT 1\n.SH NAME\ngit \\- tracker\n", encoding="utf-8"
            )
            with patch("zman.zmanp._DEFAULT_MANPATH", ()):
                with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                    with patch(
                        "zman.zmanp._apropos_commands",
                        return_value=[["/bin/man", "-k", "git"]],
                    ):
                        with patch(
                            "zman.zmanp.subprocess.run",
                            side_effect=subprocess.TimeoutExpired(["/bin/man"], 60),
                        ):
                            pages = _load_apropos_pages("git")

        self.assertEqual(pages, [ManPage("git", "1", "tracker")])

    def test_helper_output_is_decoded_with_replacement(self):
        result = subprocess.CompletedProcess(["/tools/zotman"], 0, stdout="ok\n", stderr="")
        with patch("zman.zmanp.shutil.which", return_value="/tools/zotman"):
            with patch("zman.zmanp.subprocess.run", return_value=result) as run:
                _read_page_with_zotman("printf", None, {})

        self.assertEqual(run.call_args.kwargs["errors"], "replace")
        self.assertIn("timeout", run.call_args.kwargs)


class CliTests(unittest.TestCase):
    def setUp(self):
        patcher = patch("zman.zmanp._stdio_is_terminal", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_version_is_single_sourced_and_matches_manpage(self):
        project_root = Path(__file__).parents[1]
        pyproject = (project_root / "pyproject.toml").read_text(encoding="utf-8")
        man_header = (project_root / "man" / "zman.1").read_text(
            encoding="utf-8"
        ).splitlines()[0]

        self.assertIn('dynamic = ["version"]', pyproject)
        self.assertIn('attr = "zman.__version__"', pyproject)
        self.assertIsNone(re.search(r'(?m)^version = "', pyproject))
        self.assertIn(f'"zman {__version__}"', man_header)

    def test_short_v_without_arguments_displays_version(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            result = main(["-v"])

        self.assertEqual(result, 0)
        self.assertEqual(stdout.getvalue(), f"zman {__version__}\n")

    def test_short_v_with_page_still_opens_viewer(self):
        with patch("zman.zmanp._open_page", return_value=0) as open_page:
            result = main(["-v", "sample"])

        self.assertEqual(result, 0)
        open_page.assert_called_once_with(["sample"], plain=False, notoc=False)

    def test_notoc_options_disable_table_of_contents_in_viewer(self):
        for notoc_option in ("--notoc", "-ntc"):
            with self.subTest(notoc_option=notoc_option):
                with patch("zman.zmanp._open_page", return_value=0) as open_page:
                    result = main([notoc_option, "sample"])

                self.assertEqual(result, 0)
                open_page.assert_called_once_with(
                    ["sample"], plain=False, notoc=True
                )

    def test_plain_option_prints_page_without_opening_viewer(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - plain output\n",
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("zman.zmanp.view_page") as view:
                    with contextlib.redirect_stdout(stdout):
                        result = main(["--plain", "sample"])

        self.assertEqual(result, 0)
        self.assertIn("sample - plain output", stdout.getvalue())
        view.assert_not_called()

    def test_local_zos_page_request_uses_plain_output_with_term_xterm(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - OMVS output\n",
                encoding="utf-8",
            )
            stdout = io.StringIO()
            with patch.dict(
                os.environ,
                {"MANPATH": temporary_directory, "TERM": "xterm"},
                clear=True,
            ):
                with patch("zman.zmanp.sys.platform", "zos"):
                    with patch("zman.zmanp.view_page") as view:
                        with contextlib.redirect_stdout(stdout):
                            result = main(["sample"])

        self.assertEqual(result, 0)
        self.assertIn("sample - OMVS output", stdout.getvalue())
        view.assert_not_called()

    def test_local_zos_keyword_query_prints_matches_without_selector(self):
        pages = [ManPage("printf", "1", "format and print data")]
        stdout = io.StringIO()
        with patch.dict(os.environ, {"TERM": "xterm"}, clear=True):
            with patch("zman.zmanp.sys.platform", "zos"):
                with patch("zman.zmanp._load_apropos_pages", return_value=pages):
                    with patch("zman.zmanp.select_page") as select:
                        with contextlib.redirect_stdout(stdout):
                            result = main(["-k", "print"])

        self.assertEqual(result, 0)
        self.assertIn("printf(1) - format and print data", stdout.getvalue())
        select.assert_not_called()

    def test_unknown_option_reports_usage_and_exit_status_2(self):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            with contextlib.redirect_stderr(stderr):
                result = main(["--unknown"])

        self.assertEqual(result, 2)
        self.assertIn("unknown option: --unknown", stderr.getvalue())
        self.assertIn("Usage: zman", stderr.getvalue())

    def test_help_usage_starts_with_zman_command(self):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            result = main(["-h"])

        self.assertEqual(result, 0)
        self.assertTrue(stdout.getvalue().startswith("Usage: zman [section] page\n"))
        self.assertIn("zman --zotman [arguments...]", stdout.getvalue())

    def test_zmanp_runs_as_a_script_from_its_package_directory(self):
        project_root = Path(__file__).parents[1]
        package_dir = project_root / "src" / "zman"
        result = subprocess.run(
            [sys.executable, str(package_dir / "zmanp.py"), "--version"],
            cwd=package_dir,
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"zman {__version__}")

    def test_unsupported_page_falls_back_to_zotman(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.de custom\n", encoding="utf-8"
            )
            stderr = io.StringIO()
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch(
                    "zman.zmanp._read_page_with_zotman",
                    return_value="SAMPLE - a sample page\n",
                ) as fallback:
                    with contextlib.redirect_stderr(stderr):
                        result = main(["sample"])
            self.assertEqual(result, 1)
            self.assertIn("uses unsupported syntax", stderr.getvalue())
            fallback.assert_called_once_with("sample", None, os.environ)

    def test_missing_page_falls_back_to_zotman_output(self):
        output = "git-diff - Show changes between commits\n"
        result = subprocess.CompletedProcess(
            ["/tools/zotman", "git-diff"], 0, stdout=output, stderr=""
        )
        stdout = io.StringIO()
        with patch("zman.zmanp.find_page", return_value=None):
            with patch("zman.zmanp.shutil.which", return_value="/tools/zotman"):
                with patch("zman.zmanp.subprocess.run", return_value=result) as run:
                    with contextlib.redirect_stdout(stdout):
                        status = main(["--plain", "git-diff"])

        self.assertEqual(status, 0)
        self.assertEqual(stdout.getvalue(), output)
        self.assertEqual(run.call_args.args[0], ["/tools/zotman", "git-diff"])

    def test_missing_page_reports_when_zotman_is_unavailable(self):
        stderr = io.StringIO()
        with patch("zman.zmanp.find_page", return_value=None):
            with patch("zman.zmanp.shutil.which", return_value=None):
                with contextlib.redirect_stderr(stderr):
                    status = main(["git-diff"])

        self.assertEqual(status, 1)
        self.assertIn("zotman was not found on PATH", stderr.getvalue())
        self.assertIn("manual page not found locally or through zotman", stderr.getvalue())

    def test_read_error_reports_the_local_page_source(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            page = man1 / "sample.1.gz"
            page.write_bytes(b"not a gzip stream")
            stderr = io.StringIO()

            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with contextlib.redirect_stderr(stderr):
                    status = main(["--plain", "sample"])

        self.assertEqual(status, 1)
        self.assertIn("cannot process", stderr.getvalue())
        self.assertIn(str(page), stderr.getvalue())

    def test_zotman_option_explicitly_delegates_request(self):
        with patch("zman.zmanp.shutil.which", return_value="/tools/zotman"):
            with patch("zman.zmanp.subprocess.run") as run:
                run.return_value.returncode = 23
                result = main(["--zotman", "1", "sample"])

        self.assertEqual(result, 23)
        run.assert_called_once_with(
            ["/tools/zotman", "1", "sample"], check=False
        )

    def test_supported_page_is_opened_in_viewer_without_fallback(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - example\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("zman.zmanp._read_page_with_zotman") as fallback:
                    with patch("zman.zmanp.view_page", return_value=None) as view:
                        result = main(["sample"])

            self.assertEqual(result, 0)
            view.assert_called_once()
            self.assertEqual(
                view.call_args.args[:2],
                ("NAME\n\nsample - example\n", "sample"),
            )
            fallback.assert_not_called()

    def test_no_arguments_lists_all_pages_with_dot_keyword(self):
        pages = [ManPage("printf", "1", "format and print data")]
        with patch("zman.zmanp._load_apropos_pages", return_value=pages) as load:
            with patch("zman.zmanp.select_page", return_value=None) as select:
                result = main([])

        self.assertEqual(result, 0)
        load.assert_called_once_with(".")
        select.assert_called_once_with(pages, ".")

    def test_keyword_option_lists_matching_pages(self):
        pages = [ManPage("printf", "1", "format and print data")]
        with patch("zman.zmanp._load_apropos_pages", return_value=pages) as load:
            with patch("zman.zmanp.select_page", return_value=None) as select:
                result = main(["-k", "print"])

        self.assertEqual(result, 0)
        load.assert_called_once_with("print")
        select.assert_called_once_with(pages, "print")

    def test_returns_to_page_list_after_viewing_selected_page(self):
        pages = [ManPage("printf", "1", "format and print data")]
        with patch("zman.zmanp._load_apropos_pages", return_value=pages):
            with patch(
                "zman.zmanp.select_page", side_effect=[pages[0], None]
            ) as select:
                with patch(
                    "zman.zmanp._view_page", return_value=(0, False)
                ) as view_page:
                    result = main(["-k", "print"])

        self.assertEqual(result, 0)
        self.assertEqual(select.call_count, 2)
        view_page.assert_called_once_with(["1", "printf"], notoc=False)

    def test_exits_after_command_run_from_page_list_so_output_stays_visible(self):
        pages = [ManPage("printf", "1", "format and print data")]
        for status in (0, 7):
            with self.subTest(status=status):
                with patch("zman.zmanp._load_apropos_pages", return_value=pages):
                    with patch(
                        "zman.zmanp.select_page", return_value=pages[0]
                    ) as select:
                        with patch(
                            "zman.zmanp._view_page", return_value=(status, True)
                        ):
                            result = main(["-k", "print"])

                self.assertEqual(result, status)
                select.assert_called_once()

    def test_no_arguments_page_list_exits_after_command_run(self):
        pages = [ManPage("printf", "1", "format and print data")]
        with patch("zman.zmanp._load_apropos_pages", return_value=pages):
            with patch("zman.zmanp.select_page", return_value=pages[0]) as select:
                with patch("zman.zmanp.view_page", return_value=["echo", "hi"]):
                    with patch(
                        "zman.zmanp._load_and_render_page",
                        return_value=("NAME\n\nprintf - x\n", "printf"),
                    ):
                        with patch(
                            "zman.zmanp.execute_command", return_value=0
                        ) as execute:
                            result = main([])

        self.assertEqual(result, 0)
        select.assert_called_once()
        execute.assert_called_once_with(["echo", "hi"])

    def test_keyword_word_option_filters_whole_words(self):
        pages = [
            ManPage("read", "1", "read from a file"),
            ManPage("readme", "1", "documentation"),
            ManPage("thread", "3", "thread support"),
        ]
        with patch("zman.zmanp._load_apropos_pages", return_value=pages) as load:
            with patch("zman.zmanp.select_page", return_value=None) as select:
                result = main(["-kw", "read"])

        self.assertEqual(result, 0)
        load.assert_called_once_with("read")
        select.assert_called_once_with([pages[0]], "read")

    def test_manpage_option_displays_named_page(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - example\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("zman.zmanp.view_page", return_value=None) as view:
                    result = main(["-m", "sample"])

        self.assertEqual(result, 0)
        view.assert_called_once()
        self.assertEqual(
            view.call_args.args[:2],
            ("NAME\n\nsample - example\n", "sample"),
        )

    def test_view_option_uses_local_viewer_for_page_and_section(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - example\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("zman.zmanp._fallback") as fallback:
                    with patch("zman.zmanp.view_page", return_value=None) as view:
                        result = main(["-v", "1", "sample"])

        self.assertEqual(result, 0)
        view.assert_called_once()
        self.assertEqual(view.call_args.args[1], "sample(1)")
        fallback.assert_not_called()

    def test_view_option_uses_zotman_when_local_page_is_missing(self):
        output = "missing - Example page\n"
        result = subprocess.CompletedProcess(
            ["/tools/zotman", "missing"], 0, stdout=output, stderr=""
        )
        with patch("zman.zmanp.find_page", return_value=None):
            with patch("zman.zmanp.shutil.which", return_value="/tools/zotman"):
                with patch("zman.zmanp.subprocess.run", return_value=result) as run:
                    with patch("zman.zmanp._is_line_mode_terminal", return_value=False):
                        with patch(
                            "zman.zmanp.view_page", return_value=None
                        ) as view:
                            status = main(["-v", "missing"])

        self.assertEqual(status, 0)
        view.assert_called_once()
        self.assertIn("missing - Example page", view.call_args.args[0])
        self.assertEqual(run.call_args.args[0], ["/tools/zotman", "missing"])

    def test_view_option_falls_back_for_unsupported_page(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.UNKNOWN syntax\n", encoding="utf-8"
            )
            stderr = io.StringIO()
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch(
                    "zman.zmanp._read_page_with_zotman",
                    return_value="SAMPLE - a sample page\n",
                ) as fallback:
                    with contextlib.redirect_stderr(stderr):
                        result = main(["-v", "sample"])

        self.assertEqual(result, 1)
        self.assertIn("uses unsupported syntax", stderr.getvalue())
        fallback.assert_called_once_with("sample", None, os.environ)

    def test_viewer_runs_only_the_selected_command(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - example\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch(
                    "zman.zmanp.view_page",
                    return_value=["sample", "--long option"],
                ) as view:
                    with patch("zman.zmanp.execute_command", return_value=7) as execute:
                        result = main(["sample"])

        self.assertEqual(result, 7)
        view.assert_called_once()
        self.assertEqual(
            view.call_args.args[:2],
            ("NAME\n\nsample - example\n", "sample"),
        )
        execute.assert_called_once_with(["sample", "--long option"])

    def test_viewer_does_not_execute_when_command_builder_is_cancelled(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - example\n", encoding="utf-8"
            )
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("zman.zmanp.view_page", return_value=None):
                    with patch("zman.zmanp.execute_command") as execute:
                        result = main(["sample"])

        self.assertEqual(result, 0)
        execute.assert_not_called()

    def test_missing_zotman_is_reported(self):
        stderr = io.StringIO()
        with patch("zman.zmanp._man_directories", return_value=[]):
            with patch("zman.zmanp._apropos_commands", return_value=[]):
                with contextlib.redirect_stderr(stderr):
                    result = main(["-k", "sample"])

        self.assertEqual(result, 127)
        self.assertIn("neither a separate man command nor zotman", stderr.getvalue())

    def test_apropos_query_uses_man_k_output(self):
        output = "printf (1) - format and print data\n"
        with patch(
            "zman.zmanp._apropos_commands",
            return_value=[["/bin/man", "-k", "print"]],
        ):
            with patch("zman.zmanp.subprocess.run") as run:
                run.return_value = subprocess.CompletedProcess(
                    ["/bin/man", "-k", "print"], 0, stdout=output, stderr=""
                )
                pages = _load_apropos_pages("print")

        self.assertEqual(pages, [ManPage("printf", "1", "format and print data")])
        run.assert_called_once()

    def test_apropos_falls_back_to_local_pages_when_index_has_no_match(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "git.1").write_text(
                ".TH GIT 1\n.SH NAME\ngit \\- the stupid content tracker\n"
                ".SH DESCRIPTION\nA distributed version control system.\n",
                encoding="utf-8",
            )
            for arguments in (
                ["--plain", "-k", "git"],
                ["--plain", "-kw", "git"],
            ):
                stdout = io.StringIO()
                with patch("zman.zmanp._DEFAULT_MANPATH", ()):
                    with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                        with patch(
                            "zman.zmanp._apropos_commands",
                            return_value=[["/bin/man", "-k", "git"]],
                        ):
                            with patch("zman.zmanp.subprocess.run") as run:
                                run.return_value = subprocess.CompletedProcess(
                                    ["/bin/man", "-k", "git"],
                                    0,
                                    stdout="git: nothing appropriate\n",
                                    stderr="",
                                )
                                with contextlib.redirect_stdout(stdout):
                                    result = main(arguments)

                self.assertEqual(result, 0)
                self.assertEqual(
                    stdout.getvalue(),
                    "git(1) - the stupid content tracker\n",
                )

    def test_local_keyword_search_includes_synopsis_and_description(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "storage.1").write_text(
                ".TH STORAGE 1\n.SH NAME\nstorage - data helper\n"
                ".SH SYNOPSIS\nstorage --compact\n"
                ".SH DESCRIPTION\nA distributed archive utility.\n",
                encoding="utf-8",
            )
            (man1 / "other.1").write_text(
                ".TH OTHER 1\n.SH NAME\nother - unrelated helper\n",
                encoding="utf-8",
            )
            with patch("zman.zmanp._DEFAULT_MANPATH", ()):
                with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                    pages = _local_apropos_pages("distributed")
                    synopsis_pages = _local_apropos_pages("compact")

        self.assertEqual([page.name for page in pages], ["storage"])
        self.assertIn("distributed archive utility", pages[0].search_text)
        self.assertEqual([page.name for page in synopsis_pages], ["storage"])

    def test_internal_completion_lists_page_names_by_prefix_and_section(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man3 = Path(temporary_directory) / "man3"
            man1.mkdir()
            man3.mkdir()
            (man1 / "printf.1").write_text("page", encoding="utf-8")
            (man3 / "printf.3").write_text("page", encoding="utf-8")
            stdout = io.StringIO()
            with patch("zman.zmanp._DEFAULT_MANPATH", ()):
                with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                    with contextlib.redirect_stdout(stdout):
                        result = main(["--_complete", "pri", "3"])

        self.assertEqual(result, 0)
        self.assertEqual(stdout.getvalue(), "printf\n")

    def test_apropos_skips_zmans_own_man_launcher(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man_launcher = Path(temporary_directory) / "man"
            man_launcher.write_text(
                "#!/bin/sh\nexec python3 -m zman.zmanp \"$@\"\n",
                encoding="iso-8859-1",
            )
            with patch.dict(os.environ, {"PATH": temporary_directory}):
                with patch(
                    "zman.zmanp.shutil.which",
                    side_effect=lambda command: "/tools/zotman"
                    if command == "zotman"
                    else None,
                ):
                    commands = _apropos_commands(".")

        self.assertEqual(commands, [["/tools/zotman", "-k", "."]])


if __name__ == "__main__":
    unittest.main()
