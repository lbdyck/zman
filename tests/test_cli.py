import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qman.qmanp import find_page, main


class FindPageTests(unittest.TestCase):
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


class CliTests(unittest.TestCase):
    def test_qmanp_runs_as_a_script_from_its_package_directory(self):
        project_root = Path(__file__).parents[1]
        package_dir = project_root / "src" / "qman"
        result = subprocess.run(
            [sys.executable, str(package_dir / "qmanp.py"), "--version"],
            cwd=package_dir,
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "qman 0.1.0")

    def test_unsupported_page_is_passed_to_zotman(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.de custom\n", encoding="utf-8"
            )
            stdout = io.StringIO()
            stderr = io.StringIO()
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("qman.qmanp.shutil.which", return_value="/tools/zotman"):
                    with patch("qman.qmanp.subprocess.run") as run:
                        with contextlib.redirect_stdout(stdout):
                            with contextlib.redirect_stderr(stderr):
                                run.return_value.returncode = 23
                                result = main(["sample"])
            self.assertEqual(result, 23)

            run.assert_called_once_with(["/tools/zotman", "sample"], check=False)
            self.assertIn("falling back to zotman", stderr.getvalue())

    def test_supported_page_is_rendered_without_fallback(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            man1 = Path(temporary_directory) / "man1"
            man1.mkdir()
            (man1 / "sample.1").write_text(
                ".TH SAMPLE 1\n.SH NAME\nsample - example\n", encoding="utf-8"
            )
            stdout = io.StringIO()
            with patch.dict(os.environ, {"MANPATH": temporary_directory}):
                with patch("qman.qmanp._fallback") as fallback:
                    with contextlib.redirect_stdout(stdout):
                        result = main(["sample"])

            self.assertEqual(result, 0)
            self.assertIn("sample - example", stdout.getvalue())
            fallback.assert_not_called()

    def test_missing_zotman_is_reported(self):
        stderr = io.StringIO()
        with patch("qman.qmanp.shutil.which", return_value=None):
            with contextlib.redirect_stderr(stderr):
                result = main(["-k", "sample"])

        self.assertEqual(result, 127)
        self.assertIn("zotman was not found", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
