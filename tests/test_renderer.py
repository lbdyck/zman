import gzip
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zman.renderer import (
    UnsupportedPage,
    _decode_page,
    _inline,
    _render_width,
    read_page,
    render_page,
)


class RenderPageTests(unittest.TestCase):
    def test_representative_zos_and_zopen_manual_page_corpus(self):
        fixtures = Path(__file__).parent / "fixtures" / "manpages"
        expectations = {
            "zos-command.1": (
                "zoscmd - report the status of a data set",
                "Display numeric identifiers in the report.",
                "zoscmd -n USER.DATA",
            ),
            "zopen-tools.1": (
                "ready  the environment is initialized",
                "man(1)",
                "Support page (https://example.invalid/support)",
            ),
            "mandoc-options.1": (
                "mandoc-options - demonstrate common mandoc synopsis macros",
                "[-a]",
                "[-f file]",
                "enable the optional mode.",
                "printf(1),",
            ),
        }

        for filename, expected_text in expectations.items():
            with self.subTest(page=filename):
                rendered = render_page(read_page(fixtures / filename))
                for text in expected_text:
                    self.assertIn(text, rendered)

    def test_renders_common_man_macros_and_inline_escapes(self):
        page = """.TH SAMPLE 1
.SH NAME
sample \\- do a useful thing
.PP
.B sample
prints \\fBhello\\fR.
.TP
--help
show this help
"""
        rendered = render_page(page)
        self.assertIn("NAME", rendered)
        self.assertIn("sample - do a useful thing", rendered)
        self.assertIn("prints hello.", rendered)
        self.assertIn("--help\n    show this help", rendered)

    def test_renders_groff_synopsis_macros(self):
        rendered = render_page(
            ".TH SAMPLE 1\n.SH SYNOPSIS\n.SY sample\n.OP --file path\n.YS\n"
        )

        self.assertIn("sample [--file path]", rendered)

    def test_flows_inline_macro_text_and_wraps_to_terminal_width(self):
        page = """.TH SAMPLE 1
.SH NAME
.B zeza
is a feature-rich Python
implementation inspired by the listing utility.
.TP
.B --help
Show this help message.
"""
        with patch(
            "zman.renderer.shutil.get_terminal_size",
            return_value=os.terminal_size((32, 24)),
        ):
            rendered = render_page(page)

        self.assertIn("zeza is a feature-rich Python", rendered)
        self.assertIn("implementation inspired by the", rendered)
        self.assertIn("--help\n    Show this help message.", rendered)
        self.assertTrue(all(len(line) <= 31 for line in rendered.splitlines()))

    def test_joins_quoted_font_macro_arguments_without_extra_spaces(self):
        rendered = render_page('.TH SAMPLE 1\n.BR -h ", " --help\n')

        self.assertIn("-h, --help", rendered)
        self.assertNotIn('", "', rendered)

    def test_strips_roff_foreground_and_background_color_escapes(self):
        page = r""".TH SAMPLE 1
text \m[red]red\m[] and \M[blue]blue\M[] text
"""
        rendered = render_page(page)

        self.assertIn("text red and blue text", rendered)

    def test_strips_roff_point_size_escapes(self):
        page = r""".TH SAMPLE 1
text \s-2small\s0, \s[+2]large\s[-2], and \s(10legacy\s0.
"""
        rendered = render_page(page)

        self.assertIn("text small, large, and legacy.", rendered)

    def test_strips_roff_vertical_motion_escapes(self):
        rendered = render_page(r".TH SAMPLE 1" + "\n" + r"text \uup\d normal" + "\n")

        self.assertIn("text up normal", rendered)

    def test_strips_roff_horizontal_motion_escapes(self):
        page = r""".TH SAMPLE 1
text before\h'2n'after and\h'-\w'\fBword\fR'u'next
"""
        rendered = render_page(page)

        self.assertIn("text beforeafter andnext", rendered)

    def test_joins_roff_continued_input_lines(self):
        page = r""".TH SAMPLE 1
text before\c
after
"""
        rendered = render_page(page)

        self.assertIn("text beforeafter", rendered)

    def test_renders_roff_break_escape_as_a_line_break(self):
        rendered = render_page(".TH SAMPLE 1\ntext before\\p after\n")

        self.assertIn("text before\n after", rendered)

    def test_renders_break_escape_after_string_expansion(self):
        rendered = _inline(r"before \*(br after", {"br": r"\p"})

        self.assertEqual(rendered, "before \n after")

    def test_preserves_escaped_roff_backslash(self):
        rendered = _inline(r"literal \\p and \\a")

        self.assertEqual(rendered, r"literal \p and \a")

    def test_preserves_literal_backslash_escape_before_escape_letter(self):
        for letter in ("p", "a"):
            with self.subTest(letter=letter):
                rendered = _inline(r"literal \e" + letter)
                self.assertEqual(rendered, "literal \\" + letter)

    def test_renders_roff_leader_escape_as_spacing(self):
        rendered = render_page(r".TH SAMPLE 1" + "\n" + r"text before\a after")

        self.assertIn("text before  after", rendered)

    def test_strips_roff_device_control_escape(self):
        rendered = render_page(r".TH SAMPLE 1" + "\n" + r"text \X'ps: exec 0' visible")

        self.assertIn("text  visible", rendered)

    def test_ignores_roff_page_number_character_request(self):
        rendered = render_page(".TH SAMPLE 1\n.pc %\n.SH NAME\nsample - example\n")

        self.assertIn("NAME", rendered)
        self.assertIn("sample - example", rendered)

    def test_ignores_roff_paragraph_distance_request(self):
        rendered = render_page(".TH SAMPLE 1\n.PD 0\n.SH NAME\nsample - example\n")

        self.assertIn("NAME", rendered)
        self.assertIn("sample - example", rendered)

    def test_ignores_roff_point_size_request(self):
        rendered = render_page(".TH SAMPLE 1\n.ps 12\n.SH NAME\nsample - example\n")

        self.assertIn("NAME", rendered)
        self.assertIn("sample - example", rendered)

    def test_renders_tbl_rows_without_format_declarations(self):
        page = """.TH SAMPLE 1
.SH OPTIONS
.TS
tab(:);
ll.
--short:show the short format
--branch:show branch information
_
.T&
ll.
--verbose:show more details
.TE
"""

        rendered = render_page(page)

        self.assertIn("--short  show the short format", rendered)
        self.assertIn("--branch  show branch information", rendered)
        self.assertIn("--verbose  show more details", rendered)
        self.assertNotIn("tab(:)", rendered)
        self.assertNotIn("ll.", rendered)

    def test_renders_only_active_roff_conditional_blocks(self):
        page = r""".TH SAMPLE 1
.if n \{
.B terminal text
.\}
.if t \{
.B typesetter text
.\}
"""
        rendered = render_page(page)

        self.assertIn("terminal text", rendered)
        self.assertNotIn("typesetter text", rendered)

    def test_renders_else_conditional_with_attached_opening_brace(self):
        page = r""".TH SAMPLE 1
.ie t \{
.B typesetter text
.\}
.el\{\
.B terminal text
.\}
"""

        rendered = render_page(page)

        self.assertIn("terminal text", rendered)
        self.assertNotIn("typesetter text", rendered)

    def test_closes_conditional_block_with_trailing_comment(self):
        page = r""".TH SAMPLE 1
.if n \{\
.B terminal text
.\}\" close terminal block
"""
        rendered = render_page(page)

        self.assertIn("terminal text", rendered)

    def test_closes_conditional_block_after_roff_macro(self):
        page = r""".TH SAMPLE 1
.if n \{
.B inside conditional
.br\}
.B outside conditional
"""

        rendered = render_page(page)

        self.assertIn("inside conditional", rendered)
        self.assertIn("outside conditional", rendered)

    def test_ignores_input_line_trap_macro(self):
        rendered = render_page(
            ".TH SAMPLE 1\n.it 1 ASanTrap\n.B visible text\n"
        )

        self.assertIn("visible text", rendered)
        self.assertNotIn("ASanTrap", rendered)

    def test_allows_unclosed_active_terminal_conditional_at_eof(self):
        page = ".TH SAMPLE 1\n.if n \\{\n.B terminal text\n"

        rendered = render_page(page)

        self.assertIn("terminal text", rendered)

    def test_skips_condition_using_unset_roff_register(self):
        page = r""".TH SAMPLE 1
.if \n()Y .B special device text
.if \nF .B single-character register text
.B terminal text
"""

        rendered = render_page(page)

        self.assertNotIn("special device text", rendered)
        self.assertNotIn("single-character register text", rendered)
        self.assertIn("terminal text", rendered)

    def test_evaluates_compound_roff_register_conditions(self):
        page = r""".TH SAMPLE 1
.if (\n(rF:(\n(.g==0)) .B fallback text
.if (\n(.g==1) .B groff-only text
"""

        rendered = render_page(page)

        self.assertIn("fallback text", rendered)
        self.assertNotIn("groff-only text", rendered)

    def test_renders_pod_verbatim_blocks_literally(self):
        page = """.TH SAMPLE 1
.Vb 1
.B this is literal code
.Ve
.B formatted text
"""

        rendered = render_page(page)

        self.assertEqual(rendered, ".B this is literal code\nformatted text\n")

    def test_renders_hyperlink_macros_for_page_viewer(self):
        rendered = render_page(
            ".TH LINKS 1\n"
            ".SH SEE ALSO\n"
            ".Xr printf 1\n"
            ".UR https://example.com/docs\n"
            "Online documentation\n"
            ".UE\n"
            ".Lk https://example.com Download site\n"
            ".Mt user@example.com\n"
        )

        self.assertIn("printf(1)", rendered)
        self.assertIn("https://example.com/docs", rendered)
        self.assertIn("Download site (https://example.com)", rendered)
        self.assertIn("user@example.com", rendered)

    def test_renders_plain_text(self):
        self.assertEqual(render_page("plain page\n"), "plain page\n")

    def test_normalizes_ebcdic_next_line_character(self):
        self.assertEqual(render_page("first\x85second"), "first\nsecond\n")

    def test_decodes_cp1047_page_with_no_ascii_newlines(self):
        page = ".TH SAMPLE 1\n.SH NAME\nsample - example\n"
        try:
            encoded = page.encode("cp1047")
        except LookupError:
            self.skipTest("the Python installation does not provide the cp1047 codec")
        decoded = _decode_page(encoded)

        self.assertIn(".TH SAMPLE 1", decoded)
        self.assertIn("SAMPLE", decoded)
        self.assertIn("sample - example", decoded)

    def test_renders_nofill_example_blocks_without_wrapping(self):
        page = """.TH SAMPLE 1
.SH NAME
sample - example
.nf
  first   spaced line
second line
.fi
normal wrapped text
"""

        rendered = render_page(page)

        self.assertIn("  first   spaced line", rendered)
        self.assertIn("second line", rendered)
        self.assertIn("normal wrapped text", rendered)

    def test_reads_gzip_page(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            path = Path(temporary_directory) / "sample.1.gz"
            path.write_bytes(gzip.compress(b".TH SAMPLE 1\nplain page\n"))
            self.assertEqual(read_page(path), ".TH SAMPLE 1\nplain page\n")

    def test_rejects_unknown_roff_macro_for_fallback(self):
        with self.assertRaisesRegex(UnsupportedPage, "unsupported roff macro"):
            render_page(".TH SAMPLE 1\n.custom macro\n")

    def test_handles_generated_manpage_conditionals_and_definitions(self):
        page = r""".ie \n(.g .ds Aq \(aq
.el .ds Aq '
.\" generated roff comment
.nh
.ad l
.de1 IGNORE
.B hidden
..
.TH SAMPLE 1
.SH NAME
sample \- the user's \*(Aqtool\*(Aq
.if n .sp
Visible text.
"""

        rendered = render_page(page)

        self.assertIn("sample - the user's 'tool'", rendered)
        self.assertIn("Visible text.", rendered)
        self.assertNotIn("hidden", rendered)

    def test_rejects_unknown_roff_condition_for_fallback(self):
        with self.assertRaisesRegex(UnsupportedPage, "unsupported roff condition"):
            render_page(".TH SAMPLE 1\n.if v .B conditional text\n")

    def test_rejects_unknown_roff_escape_for_fallback(self):
        with self.assertRaisesRegex(UnsupportedPage, "unsupported roff escape"):
            render_page(".TH SAMPLE 1\ntext \\Y'unknown'\n")

    def test_project_manpage_uses_supported_macros(self):
        manpage = Path(__file__).parents[1] / "man" / "zman.1"
        rendered = render_page(manpage.read_text(encoding="iso-8859-1"))
        self.assertIn("zman, man", rendered)
        self.assertIn("zotman", rendered)


class RenderWidthTests(unittest.TestCase):
    def test_manwidth_overrides_terminal_width(self):
        with patch.dict(os.environ, {"MANWIDTH": "50"}):
            self.assertEqual(_render_width(), 50)

    def test_invalid_manwidth_is_ignored(self):
        for value in ("abc", "0", "-5", ""):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"MANWIDTH": value}):
                    with patch(
                        "zman.renderer.shutil.get_terminal_size",
                        return_value=os.terminal_size((90, 24)),
                    ):
                        self.assertEqual(_render_width(), 89)

    def test_manwidth_controls_paragraph_wrapping(self):
        page = ".TH X 1\n.SH DESCRIPTION\n" + ("word " * 40) + "\n"
        with patch.dict(os.environ, {"MANWIDTH": "30"}):
            rendered = render_page(page)

        self.assertTrue(all(len(line) <= 30 for line in rendered.splitlines()))

if __name__ == "__main__":
    unittest.main()
