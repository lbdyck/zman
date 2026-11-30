import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).parents[1]


class InstallTests(unittest.TestCase):
    def test_installs_without_pip(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            prefix = Path(temporary_directory) / "prefix"
            result = subprocess.run(
                [
                    sys.executable,
                    str(PROJECT_ROOT / "install.py"),
                    "--prefix",
                    str(prefix),
                ],
                check=False,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue((prefix / "bin" / "qman").is_file())
            self.assertTrue((prefix / "bin" / "man").is_file())
            self.assertTrue(
                (prefix / "lib" / "qman-zos" / "qman" / "qmanp.py").is_file()
            )
            self.assertTrue(
                (prefix / "lib" / "qman-zos" / "qman" / "selection.py").is_file()
            )
            self.assertTrue(
                (prefix / "share" / "man" / "man1" / "qman.1").is_file()
            )


if __name__ == "__main__":
    unittest.main()
