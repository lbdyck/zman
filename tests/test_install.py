import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).parents[1]
INSTALLER = str(PROJECT_ROOT / "install.py")


def run_installer(*arguments):
    return subprocess.run(
        [sys.executable, INSTALLER, *arguments],
        check=False,
        capture_output=True,
        text=True,
    )


class InstallTests(unittest.TestCase):
    def test_installs_without_pip(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            result = run_installer("--prefix", str(prefix))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((prefix / "bin" / "zman").is_file())
            self.assertTrue((prefix / "bin" / "man").is_file())
            self.assertTrue(
                (prefix / "lib" / "zman" / "zman" / "zmanp.py").is_file()
            )
            self.assertTrue(
                (prefix / "lib" / "zman" / "zman" / "selection.py").is_file()
            )
            self.assertTrue(
                (prefix / "share" / "man" / "man1" / "zman.1").is_file()
            )
            self.assertTrue(
                (
                    prefix
                    / "share"
                    / "bash-completion"
                    / "completions"
                    / "zman"
                ).is_file()
            )
            self.assertTrue(
                (prefix / "share" / "zsh" / "site-functions" / "_zman").is_file()
            )

    def test_reinstall_removes_stale_modules(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            self.assertEqual(run_installer("--prefix", str(prefix)).returncode, 0)
            stale = prefix / "lib" / "zman" / "zman" / "qmanp.py"
            stale.write_text("# left over from an older release\n")

            result = run_installer("--prefix", str(prefix))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(stale.exists())
            self.assertTrue(
                (prefix / "lib" / "zman" / "zman" / "zmanp.py").is_file()
            )

    def test_destdir_stages_the_installation(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            stage = Path(temporary_directory) / "stage"
            prefix = Path(temporary_directory) / "prefix"
            result = run_installer(
                "--prefix", str(prefix), "--destdir", str(stage)
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(prefix.exists())
            staged_bin = stage / prefix.relative_to(prefix.anchor) / "bin" / "zman"
            self.assertTrue(staged_bin.is_file())

    def test_uninstall_removes_installed_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            self.assertEqual(run_installer("--prefix", str(prefix)).returncode, 0)

            result = run_installer("--prefix", str(prefix), "--uninstall")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((prefix / "bin" / "zman").exists())
            self.assertFalse((prefix / "bin" / "man").exists())
            self.assertFalse((prefix / "lib" / "zman").exists())
            self.assertFalse((prefix / "share" / "man" / "man1" / "zman.1").exists())

    def test_install_reports_what_it_does(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            first = run_installer("--prefix", str(prefix))
            second = run_installer("--prefix", str(prefix))

        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn(f"created directory {prefix / 'bin'}", first.stdout)
        self.assertIn(f"installed {prefix / 'bin' / 'zman'}", first.stdout)
        self.assertIn(f"installed {prefix / 'bin' / 'man'}", first.stdout)
        self.assertIn(str(Path("zman") / "zmanp.py"), first.stdout)
        self.assertIn("1 manual page", first.stdout)
        self.assertIn(f"Installed zman and man under {prefix}", first.stdout)
        self.assertIn("mandb", first.stdout)
        # A second run replaces files rather than creating them.
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn(f"updated {prefix / 'bin' / 'zman'}", second.stdout)
        self.assertNotIn("created directory", second.stdout)

    def test_install_reports_removed_stale_module(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            self.assertEqual(run_installer("--prefix", str(prefix)).returncode, 0)
            stale = prefix / "lib" / "zman" / "zman" / "qmanp.py"
            stale.write_text("# old\n")

            result = run_installer("--prefix", str(prefix))

        self.assertIn(f"removed stale module {stale}", result.stdout)

    def test_uninstall_reports_removed_and_missing_items(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            self.assertEqual(run_installer("--prefix", str(prefix)).returncode, 0)
            removed = run_installer("--prefix", str(prefix), "--uninstall")
            again = run_installer("--prefix", str(prefix), "--uninstall")

        self.assertIn(f"removed {prefix / 'bin' / 'zman'}", removed.stdout)
        self.assertIn(f"removed directory {prefix / 'lib' / 'zman'}", removed.stdout)
        self.assertIn("6 item(s) removed", removed.stdout)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertIn(f"not found {prefix / 'bin' / 'zman'}", again.stdout)
        self.assertIn("0 item(s) removed", again.stdout)

    def test_read_only_prefix_is_reported_before_any_change(self):
        spec = importlib.util.spec_from_file_location("zman_install", INSTALLER)
        installer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            read_only = SimpleNamespace(f_flag=getattr(os, "ST_RDONLY", 1))
            with (
                patch.object(os, "ST_RDONLY", read_only.f_flag, create=True),
                patch.object(os, "statvfs", return_value=read_only, create=True),
                self.assertRaises(SystemExit) as raised,
            ):
                installer.install(prefix)

            self.assertIn("read-only file system", str(raised.exception))
            self.assertIn("--prefix", str(raised.exception))
            self.assertFalse(prefix.exists())

    def test_relative_prefix_is_rejected(self):
        result = run_installer("--prefix", "relative/prefix")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("absolute", result.stderr)


if __name__ == "__main__":
    unittest.main()
