#!/usr/bin/env python3
"""Command-line entry point for qman and its man-compatible alias."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Mapping, Optional

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qman import __version__
from qman.renderer import UnsupportedPage, read_page, render_page

_COMPRESSION_SUFFIXES = (".gz", ".bz2", ".xz")
_DEFAULT_MANPATH = (
    "/usr/share/man",
    "/usr/local/share/man",
    "/usr/man",
    "/usr/local/man",
)
_SECTION_PATTERN = re.compile(r"^[0-9][A-Za-z0-9]*$")


def _man_directories(env: dict[str, str]) -> list[Path]:
    configured = env.get("MANPATH")
    roots = configured.split(os.pathsep) if configured else list(_DEFAULT_MANPATH)
    directories: list[Path] = []
    for root in roots:
        if not root:
            continue
        path = Path(root)
        if path.name.startswith("man") and path.is_dir():
            directories.append(path)
            continue
        try:
            children = sorted(
                child for child in path.iterdir()
                if child.is_dir() and child.name.startswith("man")
            )
        except OSError:
            continue
        directories.extend(children)
    return directories


def find_page(name: str, section: Optional[str], env: Mapping[str, str]) -> Optional[Path]:
    """Find a page using MANPATH and standard man-directory layouts."""
    direct_path = Path(name)
    if direct_path.is_file():
        return direct_path

    if section is None:
        match = re.fullmatch(r"(.+)\(([0-9][A-Za-z0-9]*)\)", name)
        if match:
            name, section = match.groups()

    candidates: list[Path] = []
    for directory in _man_directories(env):
        try:
            for entry in directory.iterdir():
                if not entry.is_file():
                    continue
                filename = entry.name
                for compression in ("", *_COMPRESSION_SUFFIXES):
                    suffix = filename.removesuffix(compression) if compression else filename
                    match = re.fullmatch(r"(.+)\.([0-9][A-Za-z0-9]*)", suffix)
                    if not match:
                        continue
                    page_name, page_section = match.groups()
                    if page_name == name and (section is None or section == page_section):
                        candidates.append(entry)
                        break
        except OSError:
            continue
    return sorted(candidates, key=lambda path: (path.suffix, str(path)))[0] if candidates else None


def _requested_page(arguments: list[str]) -> Optional[tuple[str, Optional[str]]]:
    if len(arguments) == 1 and not arguments[0].startswith("-"):
        return arguments[0], None
    if (
        len(arguments) == 2
        and _SECTION_PATTERN.fullmatch(arguments[0])
        and not arguments[1].startswith("-")
    ):
        return arguments[1], arguments[0]
    return None


def _fallback(arguments: list[str], reason: str) -> int:
    print(f"qman: {reason}; falling back to zotman", file=sys.stderr)
    zotman = shutil.which("zotman")
    if zotman is None:
        print("qman: zotman was not found on PATH", file=sys.stderr)
        return 127
    try:
        return subprocess.run([zotman, *arguments], check=False).returncode
    except OSError as exc:
        print(f"qman: unable to run zotman: {exc}", file=sys.stderr)
        return 127


def _usage() -> str:
    return (
        "Usage: man [section] page\n"
        "       qman [section] page\n"
        "       qman path-to-page\n"
        "Unsupported requests and pages are passed to zotman.\n"
    )


def main(argv: Optional[list[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments in (["-h"], ["--help"]):
        print(_usage(), end="")
        return 0
    if arguments in (["-V"], ["--version"]):
        print(f"qman {__version__}")
        return 0

    request = _requested_page(arguments)
    if request is None:
        return _fallback(arguments, "request is not supported locally")

    page_name, section = request
    page_path = find_page(page_name, section, os.environ)
    if page_path is None:
        return _fallback(arguments, f"manual page {page_name!r} was not found")

    try:
        rendered = render_page(read_page(page_path))
    except (OSError, UnsupportedPage) as exc:
        return _fallback(arguments, f"cannot process {page_path}: {exc}")

    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
