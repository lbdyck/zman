import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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

    def test_relative_prefix_is_rejected(self):
        result = run_installer("--prefix", "relative/prefix")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("absolute", result.stderr)


if __name__ == "__main__":
    unittest.main()
