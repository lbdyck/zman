"""Install qman-zos without a package manager."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def install(prefix: Path) -> None:
    if not prefix.is_absolute():
        raise SystemExit("installation prefix must be an absolute path")

    source = Path(__file__).resolve().parent
    bin_dir = prefix / "bin"
    package_dir = prefix / "lib" / "qman-zos" / "qman"
    man_dir = prefix / "share" / "man" / "man1"
    bin_dir.mkdir(parents=True, exist_ok=True)
    package_dir.mkdir(parents=True, exist_ok=True)
    man_dir.mkdir(parents=True, exist_ok=True)

    for module in (source / "src" / "qman").glob("*.py"):
        destination = package_dir / module.name
        shutil.copyfile(module, destination)
        destination.chmod(0o755 if module.name == "qmanp.py" else 0o644)

    launcher_source = source / "qman-launcher.sh"
    launchers = (bin_dir / "qman", bin_dir / "man")
    for launcher in launchers:
        shutil.copyfile(launcher_source, launcher)
        launcher.chmod(0o755)

    manpage = man_dir / "qman.1"
    shutil.copyfile(source / "man" / "qman.1", manpage)
    manpage.chmod(0o644)

    chtag = shutil.which("chtag")
    if chtag is None:
        print("warning: chtag not found; installed files were not tagged", file=sys.stderr)
    else:
        for path in (*launchers, *package_dir.glob("*.py"), manpage):
            subprocess.run(
                [chtag, "-tc", "ISO8859-1", str(path)],
                check=True,
            )

    print(f"Installed qman and man under {prefix}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Install qman-zos without pip")
    parser.add_argument(
        "--prefix",
        default=os.environ.get("PREFIX", "/usr/local"),
        help="installation prefix (default: PREFIX or /usr/local)",
    )
    arguments = parser.parse_args()
    install(Path(arguments.prefix).expanduser())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
