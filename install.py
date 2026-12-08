"""Install zman without a package manager."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path


def _staged(prefix: Path, destdir: Path | None) -> Path:
    """Return ``prefix`` rooted under ``destdir`` (for packaging)."""
    if destdir is None:
        return prefix
    return destdir / prefix.relative_to(prefix.anchor)


def _tag(paths: list[Path]) -> None:
    chtag = shutil.which("chtag")
    if chtag is None:
        print("warning: chtag not found; installed files were not tagged", file=sys.stderr)
        return
    for path in paths:
        result = subprocess.run(
            [chtag, "-tc", "ISO8859-1", str(path)],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            detail = result.stderr.strip() or f"exit status {result.returncode}"
            print(f"warning: unable to tag {path}: {detail}", file=sys.stderr)


def install(prefix: Path, destdir: Path | None = None) -> None:
    if not prefix.is_absolute():
        raise SystemExit("installation prefix must be an absolute path")

    source = Path(__file__).resolve().parent
    root = _staged(prefix, destdir)
    bin_dir = root / "bin"
    package_dir = root / "lib" / "zman" / "zman"
    man_dir = root / "share" / "man" / "man1"
    bin_dir.mkdir(parents=True, exist_ok=True)
    package_dir.mkdir(parents=True, exist_ok=True)
    man_dir.mkdir(parents=True, exist_ok=True)

    modules = sorted((source / "src" / "zman").glob("*.py"))
    current = {module.name for module in modules}
    # Remove modules left behind by an earlier release (for example, renamed files).
    for stale in package_dir.glob("*.py"):
        if stale.name not in current:
            stale.unlink()
            print(f"Removed stale module {stale.name}")
    for cache in package_dir.glob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)

    for module in modules:
        destination = package_dir / module.name
        shutil.copyfile(module, destination)
        destination.chmod(0o755 if module.name == "zmanp.py" else 0o644)

    launcher_source = source / "zman-launcher.sh"
    launchers = (bin_dir / "zman", bin_dir / "man")
    for launcher in launchers:
        shutil.copyfile(launcher_source, launcher)
        launcher.chmod(0o755)

    manpage = man_dir / "zman.1"
    shutil.copyfile(source / "man" / "zman.1", manpage)
    manpage.chmod(0o644)

    _tag([*launchers, *package_dir.glob("*.py"), manpage])

    print(f"Installed zman and man under {root}")


def uninstall(prefix: Path, destdir: Path | None = None) -> None:
    if not prefix.is_absolute():
        raise SystemExit("installation prefix must be an absolute path")

    root = _staged(prefix, destdir)
    for launcher in (root / "bin" / "zman", root / "bin" / "man"):
        if launcher.is_file():
            launcher.unlink()
    manpage = root / "share" / "man" / "man1" / "zman.1"
    if manpage.is_file():
        manpage.unlink()
    shutil.rmtree(root / "lib" / "zman", ignore_errors=True)
    print(f"Removed zman and man from {root}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Install zman without pip")
    parser.add_argument(
        "--prefix",
        default=os.environ.get("PREFIX", "/usr/local"),
        help="installation prefix (default: PREFIX or /usr/local)",
    )
    parser.add_argument(
        "--destdir",
        default=os.environ.get("DESTDIR"),
        help="stage the installation under this directory (default: DESTDIR)",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="remove a previous installation instead of installing",
    )
    arguments = parser.parse_args()
    prefix = Path(arguments.prefix).expanduser()
    destdir = Path(arguments.destdir).expanduser() if arguments.destdir else None
    if arguments.uninstall:
        uninstall(prefix, destdir)
    else:
        install(prefix, destdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
