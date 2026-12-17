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


def _make_directory(path: Path) -> None:
    if path.is_dir():
        return
    path.mkdir(parents=True, exist_ok=True)
    print(f"  created directory {path}")


def _check_writable(root: Path) -> None:
    """Exit with guidance when ``root`` cannot be written, before changing anything."""
    existing = root
    while not existing.exists() and existing != existing.parent:
        existing = existing.parent
    reason = None
    try:
        if os.statvfs(existing).f_flag & os.ST_RDONLY:
            reason = "is on a read-only file system"
    except (AttributeError, OSError):
        pass
    if reason is None and not os.access(existing, os.W_OK):
        reason = "is not writable by this user"
    if reason:
        raise SystemExit(
            f"error: {existing} {reason}.\n"
            "Choose a writable location, for example:\n"
            '  python install.py --prefix "$HOME/.local"\n'
            "or remount the file system read/write (or use a user with write access) "
            "and run the installer again."
        )


def _copy(source: Path, destination: Path, mode: int) -> str:
    """Copy ``source`` to ``destination`` and report whether it was new or replaced."""
    existed = destination.exists()
    shutil.copyfile(source, destination)
    destination.chmod(mode)
    action = "updated" if existed else "installed"
    print(f"  {action} {destination} (mode {mode:04o})")
    return action


def _tag(paths: list[Path]) -> int:
    """Tag ``paths`` as ISO8859-1 with ``chtag``; return the number tagged."""
    chtag = shutil.which("chtag")
    if chtag is None:
        print("warning: chtag not found; installed files were not tagged", file=sys.stderr)
        return 0
    print(f"Tagging {len(paths)} file(s) as ISO8859-1 with {chtag}")
    tagged = 0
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
        else:
            tagged += 1
            print(f"  tagged {path}")
    return tagged


def install(prefix: Path, destdir: Path | None = None) -> None:
    if not prefix.is_absolute():
        raise SystemExit("installation prefix must be an absolute path")

    source = Path(__file__).resolve().parent
    root = _staged(prefix, destdir)
    bin_dir = root / "bin"
    package_dir = root / "lib" / "zman" / "zman"
    man_dir = root / "share" / "man" / "man1"
    bash_completion_dir = root / "share" / "bash-completion" / "completions"
    zsh_completion_dir = root / "share" / "zsh" / "site-functions"

    print(f"Installing zman from {source}")
    print(f"Prefix: {prefix}")
    if destdir is not None:
        print(f"Staging under: {destdir}")

    _check_writable(root)
    print("Creating directories")
    for directory in (
        bin_dir,
        package_dir,
        man_dir,
        bash_completion_dir,
        zsh_completion_dir,
    ):
        _make_directory(directory)

    modules = sorted((source / "src" / "zman").glob("*.py"))
    current = {module.name for module in modules}

    # Remove modules left behind by an earlier release (for example, renamed files).
    stale_modules = sorted(
        path for path in package_dir.glob("*.py") if path.name not in current
    )
    caches = sorted(package_dir.glob("__pycache__"))
    if stale_modules or caches:
        print("Cleaning previous installation")
    for stale in stale_modules:
        stale.unlink()
        print(f"  removed stale module {stale}")
    for cache in caches:
        shutil.rmtree(cache)
        print(f"  removed bytecode cache {cache}")

    print(f"Copying {len(modules)} Python module(s) to {package_dir}")
    for module in modules:
        _copy(module, package_dir / module.name, 0o755 if module.name == "zmanp.py" else 0o644)

    launcher_source = source / "zman-launcher.sh"
    launchers = (bin_dir / "zman", bin_dir / "man")
    print(f"Installing launchers in {bin_dir}")
    for launcher in launchers:
        _copy(launcher_source, launcher, 0o755)

    print(f"Installing manual page in {man_dir}")
    manpage = man_dir / "zman.1"
    _copy(source / "man" / "zman.1", manpage, 0o644)

    completions = (
        (source / "completions" / "bash" / "zman", bash_completion_dir / "zman"),
        (source / "completions" / "zsh" / "_zman", zsh_completion_dir / "_zman"),
    )
    print("Installing Bash and Zsh completions")
    for completion_source, completion_destination in completions:
        _copy(completion_source, completion_destination, 0o644)

    installed = [
        *launchers,
        *sorted(package_dir.glob("*.py")),
        manpage,
        *(destination for _source, destination in completions),
    ]
    tagged = _tag(installed)

    print()
    print(f"Installed zman and man under {root}")
    print(
        f"  {len(modules)} module(s), {len(launchers)} launcher(s), 1 manual page"
        ", 2 shell completion file(s)"
        + (f", {tagged} file(s) tagged" if tagged else "")
    )
    print(f"Make sure {prefix / 'bin'} is first on PATH, then run: hash -r")
    print("To index the manual page, run: mandb")


def uninstall(prefix: Path, destdir: Path | None = None) -> None:
    if not prefix.is_absolute():
        raise SystemExit("installation prefix must be an absolute path")

    root = _staged(prefix, destdir)
    print(f"Uninstalling zman from {root}")
    removed = 0
    targets = (
        root / "bin" / "zman",
        root / "bin" / "man",
        root / "share" / "man" / "man1" / "zman.1",
        root / "share" / "bash-completion" / "completions" / "zman",
        root / "share" / "zsh" / "site-functions" / "_zman",
    )
    for target in targets:
        if target.is_file():
            target.unlink()
            removed += 1
            print(f"  removed {target}")
        else:
            print(f"  not found {target}")
    library = root / "lib" / "zman"
    if library.is_dir():
        shutil.rmtree(library)
        removed += 1
        print(f"  removed directory {library}")
    else:
        print(f"  not found {library}")

    print()
    print(f"Removed zman and man from {root} ({removed} item(s) removed)")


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
    action = uninstall if arguments.uninstall else install
    try:
        action(prefix, destdir)
    except OSError as exc:
        raise SystemExit(
            f"error: {exc}\n"
            "If the prefix is read-only or not writable, use --prefix with a writable directory."
        ) from exc
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
