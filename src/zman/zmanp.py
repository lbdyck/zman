#!/usr/bin/env python3
"""Command-line entry point for zman and its man-compatible alias."""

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

from zman import __version__
from zman.command_viewer import CommandViewerError, execute_command, view_page
from zman.renderer import UnsupportedPage, read_page, render_page
from zman.selection import (
    ManPage,
    SelectionError,
    filter_pages,
    parse_apropos_output,
    rank_pages,
    select_page,
)

_COMPRESSION_SUFFIXES = (".gz", ".bz2", ".xz")
_SUBPROCESS_TIMEOUT = 60
_DEFAULT_MANPATH = (
    "/usr/share/man",
    "/usr/local/share/man",
    "/usr/man",
    "/usr/local/man",
)
_SECTION_PATTERN = re.compile(r"^[0-9][A-Za-z0-9]*$")


def _locale_name(env: Mapping[str, str]) -> str:
    """Return the language part of the locale, with POSIX mapped to C."""
    name = env.get("LC_ALL") or env.get("LC_MESSAGES") or env.get("LANG") or "C"
    name = re.split(r"[.@]", name, maxsplit=1)[0]
    return "C" if not name or name == "POSIX" else name


def _manpath_roots(env: Mapping[str, str]) -> list[str]:
    """Expand ``MANPATH`` (including ``%L``) and append the default roots."""
    configured = env.get("MANPATH")
    locale_name = _locale_name(env)
    roots: list[str] = []
    for root in configured.split(os.pathsep) if configured else []:
        if "%L" not in root:
            roots.append(root)
            continue
        roots.append(root.replace("%L", locale_name))
        if locale_name != "C":
            roots.append(root.replace("%L", "C"))
    roots.extend(_DEFAULT_MANPATH)
    return roots


def _installed_man_roots() -> list[str]:
    """Return existing ``share/man`` directories next to this installation."""
    parents = Path(__file__).resolve().parents
    if len(parents) <= 3:
        return []
    candidates = (parents[3] / "share" / "man", parents[3].parent / "share" / "man")
    return [str(path) for path in candidates if path.is_dir()]


def _section_directories(root: str) -> list[Path]:
    """Return the ``man<section>`` directories that ``root`` provides."""
    path = Path(root)
    section = path.name[3:] if path.name.startswith("man") else ""
    if _SECTION_PATTERN.fullmatch(section) and path.is_dir():
        return [path]
    try:
        children = sorted(
            child for child in path.iterdir()
            if child.is_dir()
            and child.name.startswith("man")
            and _SECTION_PATTERN.fullmatch(child.name[3:])
        )
    except OSError:
        return []
    if children:
        return children
    return [path] if path.name == "man" and path.is_dir() else []


def _man_directories(env: Mapping[str, str]) -> list[Path]:
    roots = dict.fromkeys(_installed_man_roots() + _manpath_roots(env))
    directories: list[Path] = []
    for root in roots:
        if root:
            directories.extend(_section_directories(root))
    return directories


def _run_captured(
    command: list[str], env: Optional[Mapping[str, str]] = None
) -> subprocess.CompletedProcess:
    """Run a helper command and capture its text output.

    Undecodable bytes are replaced instead of raising, and the command is
    abandoned after ``_SUBPROCESS_TIMEOUT`` seconds so a hung helper cannot
    freeze zman.  Callers must handle ``OSError`` and
    ``subprocess.TimeoutExpired``.
    """
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=_SUBPROCESS_TIMEOUT,
        env=None if env is None else {**os.environ, **env},
    )


_NAME_HEADING = re.compile(r'(?i)^\.SH\s+"?NAME"?\s*$')
_SECTION_MACRO = re.compile(r"^\.S[HS]\b")
_SECTION_HEADING = re.compile(r'(?i)^\.SH\s+(?:"([^"]+)"|(.+?))\s*$')


def _name_snippet(text: str) -> str:
    """Return the page preamble through the NAME section, if it can be isolated."""
    lines = text.splitlines()
    start = next(
        (index for index, line in enumerate(lines) if _NAME_HEADING.match(line)),
        None,
    )
    if start is None:
        return text
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if _SECTION_MACRO.match(lines[index])
        ),
        None,
    )
    if end is None:
        return text
    return "\n".join(lines[:end]) + "\n"


def _searchable_snippet(text: str) -> str:
    """Keep the page preamble and sections useful for local keyword search."""
    lines = text.splitlines()
    sections: list[tuple[int, int, str]] = []
    for index, line in enumerate(lines):
        match = _SECTION_HEADING.match(line)
        if match:
            heading = (match.group(1) or match.group(2) or "").strip().upper()
            sections.append((index, len(lines), heading))
            if len(sections) > 1:
                previous = sections[-2]
                sections[-2] = (previous[0], index, previous[2])
    if not sections:
        return text

    selected = lines[: sections[0][0]]
    for start, end, heading in sections:
        if heading in {"NAME", "SYNOPSIS", "DESCRIPTION"}:
            selected.extend(lines[start:end])
    return "\n".join(selected) + "\n"


def _page_description(path: Path) -> str:
    """Read the page's NAME description."""
    return _page_search_content(path)[0]


def _page_search_content(path: Path) -> tuple[str, str]:
    text = read_page(path)
    snippet = _searchable_snippet(text)
    try:
        rendered = render_page(snippet)
    except UnsupportedPage:
        name_snippet = _name_snippet(text)
        try:
            rendered = render_page(name_snippet)
        except UnsupportedPage:
            if name_snippet == text:
                raise
            rendered = render_page(text)
    return _name_description(rendered), rendered


def _name_description(rendered: str) -> str:
    in_name_section = False
    for line in rendered.splitlines():
        value = line.strip()
        if not in_name_section:
            in_name_section = value.upper() == "NAME"
            continue
        if not value:
            continue
        if value.isupper():
            return ""
        match = re.match(r"^.+?\s+-\s+(.+)$", value)
        if match:
            return match.group(1).strip()
    return ""


def _local_apropos_pages(keyword: str) -> list[ManPage]:
    pages: list[ManPage] = []
    seen: set[tuple[str, str]] = set()
    scan_error: Optional[Exception] = None
    for directory in _man_directories(os.environ):
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_file():
                continue
            identity = _manpage_identity(entry)
            if identity is None:
                continue
            name, section = identity
            key = (name, section)
            if key in seen:
                continue
            try:
                description, search_text = _page_search_content(entry)
            except (OSError, UnsupportedPage) as exc:
                scan_error = scan_error or exc
                continue
            if description:
                pages.append(ManPage(name, section, description, search_text))
                seen.add(key)

    if scan_error is not None:
        print(
            f"zman: unable to read a local manual page: {scan_error}",
            file=sys.stderr,
        )
    if keyword == ".":
        return pages
    return filter_pages(pages, keyword)


def _manpage_identity(path: Path) -> Optional[tuple[str, str]]:
    filename = path.name
    for compression in _COMPRESSION_SUFFIXES:
        if filename.endswith(compression):
            filename = filename[: -len(compression)]
            break
    match = re.fullmatch(r"(.+)\.([0-9][A-Za-z0-9]*)", filename)
    return (match.group(1), match.group(2)) if match else None


def find_page(name: str, section: Optional[str], env: Mapping[str, str]) -> Optional[Path]:
    """Find a page using MANPATH and standard man-directory layouts."""
    direct_path = Path(name).expanduser()
    explicit_path = (
        direct_path.is_absolute()
        or "/" in name
        or "\\" in name
        or name.startswith(("~", "."))
    )
    if explicit_path and direct_path.is_file():
        return direct_path

    if section is None:
        match = re.fullmatch(r"(.+)\(([0-9][A-Za-z0-9]*)\)", name)
        if match:
            name, section = match.groups()

    directories = _man_directories(env)
    candidates = _direct_candidates(directories, name, section)
    if not candidates:
        candidates = _scanned_candidates(directories, name, section)
    if candidates:
        return sorted(candidates, key=lambda path: (path.suffix, str(path)))[0]
    return _find_page_with_man(name, section, env)


def _directory_section(directory: Path) -> str:
    return directory.name[3:] if directory.name.startswith("man") else ""


def _direct_candidates(
    directories: list[Path], name: str, section: Optional[str]
) -> list[Path]:
    """Look up ``name.<section>[.gz|.bz2|.xz]`` by name, without listing directories.

    Directories that are not ``man<section>`` are scanned, since the page's
    section cannot be inferred from them.
    """
    candidates: list[Path] = []
    for directory in directories:
        directory_section = _directory_section(directory)
        if not _SECTION_PATTERN.fullmatch(directory_section):
            candidates.extend(_scanned_candidates([directory], name, section))
            continue
        if section is not None and section != directory_section:
            continue
        for suffix in ("", *_COMPRESSION_SUFFIXES):
            entry = directory / f"{name}.{directory_section}{suffix}"
            try:
                if entry.is_file():
                    candidates.append(entry)
            except OSError:
                continue
    return candidates


def _scanned_candidates(
    directories: list[Path], name: str, section: Optional[str]
) -> list[Path]:
    """Find pages by listing each directory (handles sections such as ``1p``)."""
    candidates: list[Path] = []
    for directory in directories:
        try:
            for entry in directory.iterdir():
                if not entry.is_file():
                    continue
                identity = _manpage_identity(entry)
                if identity is None:
                    continue
                page_name, page_section = identity
                if page_name == name and (section is None or section == page_section):
                    candidates.append(entry)
        except OSError:
            continue
    return candidates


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


def _fallback(arguments: list[str]) -> int:
    zotman = shutil.which("zotman")
    if zotman is None:
        print("zman: zotman was not found on PATH", file=sys.stderr)
        return 127
    try:
        return subprocess.run([zotman, *arguments], check=False).returncode
    except OSError as exc:
        print(f"zman: unable to run zotman: {exc}", file=sys.stderr)
        return 127


def _stdio_is_terminal() -> bool:
    """True when both stdin and stdout are terminals (curses can run)."""
    for stream in (sys.stdin, sys.stdout):
        isatty = getattr(stream, "isatty", None)
        if isatty is None or not isatty():
            return False
    return True


def _is_line_mode_terminal() -> bool:
    term = os.environ.get("TERM", "").lower()
    return (
        not _stdio_is_terminal()
        or term == "dumb"
        or bool(re.search(r"327[0-9]", term))
        or (
            sys.platform == "zos"
            and not (
                os.environ.get("SSH_TTY") or os.environ.get("SSH_CONNECTION")
            )
        )
    )


def _usage() -> str:
    return (
        "Usage: zman [section] page\n"
        "       zman -v [section] page\n"
        "       zman -v\n"
        "       zman --view [section] page\n"
        "       zman -m, --manpage page\n"
        "       zman --plain [section] page\n"
        "       zman --notoc, -ntc [section] page\n"
        "       zman -k keyword\n"
        "       zman -kw word\n"
        "       zman --plain -k keyword\n"
        "       zman -h, --help\n"
        "       zman -V, --version\n"
        "       zman --zotman [arguments...]\n"
        "       zman path-to-page\n"
        "       zman\n"
        "With no page, zman lists the results of man -k .\n"
        "-v without a page displays the version, like --version.\n"
        "--plain prints pages or keyword matches without opening a curses screen.\n"
        "--notoc, -ntc disables the interactive table of contents.\n"
        "Page requests use the local viewer; use --zotman to delegate explicitly.\n"
    )


def _is_zman_launcher(path: Path) -> bool:
    try:
        return b"zman.zmanp" in path.read_bytes()[:4096]
    except OSError:
        return False


def _find_external_man() -> Optional[str]:
    for path_entry in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(path_entry or ".") / "man"
        if not candidate.is_file() or _is_zman_launcher(candidate):
            continue
        if os.name != "nt" and not os.access(candidate, os.X_OK):
            continue
        return str(candidate)
    return None


def _find_page_with_man(
    name: str, section: Optional[str], env: Mapping[str, str]
) -> Optional[Path]:
    man = _find_external_man()
    if man is None:
        return None
    command = [man, "-w"]
    if section is not None:
        command.append(section)
    command.append(name)
    try:
        result = _run_captured(command, env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"zman: unable to ask {man} for page location: {exc}", file=sys.stderr)
        return None
    if result.returncode != 0:
        if result.stderr.strip():
            print(f"zman: {result.stderr.strip()}", file=sys.stderr)
        return None
    for location in result.stdout.splitlines():
        path = Path(location.strip())
        if not path.is_file():
            continue
        identity = _manpage_identity(path)
        if identity is None or identity[0] != name or (
            section is not None and identity[1] != section
        ):
            continue
        return path
    return None


def _read_page_with_zotman(
    name: str, section: Optional[str], env: Mapping[str, str]
) -> Optional[str]:
    zotman = shutil.which("zotman")
    if zotman is None:
        print("zman: zotman was not found on PATH", file=sys.stderr)
        return None
    command = [zotman]
    if section is not None:
        command.append(section)
    command.append(name)
    try:
        result = _run_captured(command, env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"zman: unable to run zotman: {exc}", file=sys.stderr)
        return None
    if result.returncode != 0:
        error = result.stderr.strip() or f"zotman exited with status {result.returncode}"
        print(f"zman: unable to retrieve {name}: {error}", file=sys.stderr)
        return None
    if not result.stdout.strip():
        print(f"zman: zotman returned no page content for {name}", file=sys.stderr)
        return None
    return result.stdout


def _apropos_commands(keyword: str) -> list[list[str]]:
    commands: list[list[str]] = []
    man = _find_external_man()
    if man is not None:
        commands.append([man, "-k", keyword])
    zotman = shutil.which("zotman")
    if zotman is not None:
        commands.append([zotman, "-k", keyword])
    return commands


def _load_apropos_pages(keyword: str) -> Optional[list[ManPage]]:
    commands = _apropos_commands(keyword)
    last_error = ""
    for command in commands:
        try:
            result = _run_captured(command)
        except (OSError, subprocess.TimeoutExpired) as exc:
            last_error = f"unable to run {command[0]}: {exc}"
            continue
        if result.returncode != 0:
            last_error = result.stderr.strip() or (
                f"{command[0]} -k exited with status {result.returncode}"
            )
            continue
        pages = parse_apropos_output(result.stdout)
        if pages:
            return pages
        if result.stdout.strip():
            last_error = f"{command[0]} -k returned no parseable manual pages"

    local_pages = _local_apropos_pages(keyword)
    if local_pages:
        return local_pages
    if not commands:
        print(
            "zman: neither a separate man command nor zotman is available for man -k",
            file=sys.stderr,
        )
        return None
    if last_error:
        print(f"zman: unable to list manual pages: {last_error}", file=sys.stderr)
        return None
    return []


def _select_from_index(
    keyword: str,
    whole_word: bool = False,
    plain: bool = False,
    notoc: bool = False,
) -> int:
    pages = _load_apropos_pages(keyword)
    if pages is None:
        return 127
    if whole_word:
        pages = filter_pages(pages, keyword, whole_word=True)
    pages = rank_pages(pages, keyword)
    if not pages:
        print(f"zman: no manual pages match {keyword!r}", file=sys.stderr)
        return 1
    if plain or _is_line_mode_terminal():
        for page in pages:
            print(page.label)
        return 0
    while True:
        try:
            selected = select_page(pages, keyword)
        except SelectionError as exc:
            print(f"zman: {exc}", file=sys.stderr)
            return 1
        if selected is None:
            return 0
        result, command_ran = _view_page(
            [selected.section, selected.name], notoc=notoc
        )
        if result != 0 or command_ran:
            return result


def _local_page_names(
    prefix: str,
    section: Optional[str],
    env: Mapping[str, str],
) -> list[str]:
    names: set[str] = set()
    for directory in _man_directories(env):
        try:
            for entry in directory.iterdir():
                if not entry.is_file():
                    continue
                identity = _manpage_identity(entry)
                if identity is None or (section and identity[1] != section):
                    continue
                if identity[0].casefold().startswith(prefix.casefold()):
                    names.add(identity[0])
        except OSError:
            continue
    return sorted(names, key=str.casefold)


def _load_and_render_page(
    name: str, section: Optional[str], env: Mapping[str, str]
) -> tuple[Optional[str], str]:
    page_path = find_page(name, section, env)
    if page_path is not None:
        try:
            return render_page(read_page(page_path)), str(page_path)
        except UnsupportedPage as exc:
            fallback_text = _read_page_with_zotman(name, section, env)
            if fallback_text is None:
                raise
            print(
                f"zman: {page_path} uses unsupported syntax ({exc}); using zotman",
                file=sys.stderr,
            )
            return render_page(fallback_text), f"zotman output for {name}"

    page_text = _read_page_with_zotman(name, section, env)
    if page_text is None:
        return None, f"zotman output for {name}"
    return render_page(page_text), f"zotman output for {name}"


def _load_linked_page(
    name: str, section: Optional[str]
) -> Optional[tuple[str, str]]:
    try:
        rendered, _source = _load_and_render_page(name, section, os.environ)
    except (OSError, UnsupportedPage) as exc:
        page_path = find_page(name, section, os.environ)
        source = str(page_path) if page_path is not None else f"zotman output for {name}"
        raise CommandViewerError(
            f"cannot process linked page {source}: {exc}"
        ) from exc
    if rendered is None:
        return None
    title = f"{name}({section})" if section else name
    return title, rendered


def _open_page(
    arguments: list[str],
    plain: bool = False,
    notoc: bool = False,
) -> int:
    return _view_page(arguments, plain=plain, notoc=notoc)[0]


def _view_page(
    arguments: list[str],
    plain: bool = False,
    notoc: bool = False,
) -> tuple[int, bool]:
    """Show a page and return ``(exit_status, command_ran)``.

    ``command_ran`` is True when the user chose Execute in the viewer's command
    builder and the command was run.
    """
    request = _requested_page(arguments)
    if request is None:
        print("zman: request is not supported by the local viewer", file=sys.stderr)
        return 2, False

    page_name, section = request
    try:
        rendered, _source = _load_and_render_page(page_name, section, os.environ)
        if rendered is None:
            print(
                f"zman: manual page not found locally or through zotman: {page_name}",
                file=sys.stderr,
            )
            return 1, False
    except (OSError, UnsupportedPage) as exc:
        page_path = find_page(page_name, section, os.environ)
        source = str(page_path) if page_path is not None else f"zotman output for {page_name}"
        print(f"zman: cannot process {source}: {exc}", file=sys.stderr)
        return 1, False

    if plain or _is_line_mode_terminal():
        sys.stdout.write(rendered)
        return 0, False

    try:
        title = f"{page_name}({section})" if section else page_name
        command = view_page(rendered, title, _load_linked_page, notoc=notoc)
    except CommandViewerError as exc:
        print(f"zman: {exc}", file=sys.stderr)
        return 1, False
    if command is not None:
        return execute_command(command), True
    return 0, False


def _extract_flags(arguments: list[str]) -> tuple[bool, bool, list[str]]:
    """Remove the global ``--plain`` and ``--notoc``/``-ntc`` flags.

    Returns ``(plain, notoc, remaining_arguments)``.
    """
    plain = "--plain" in arguments
    notoc = "--notoc" in arguments or "-ntc" in arguments
    remaining = [
        argument
        for argument in arguments
        if argument not in ("--plain", "--notoc", "-ntc")
    ]
    return plain, notoc, remaining


def _complete(arguments: list[str]) -> int:
    """Print completion candidates for ``--_complete prefix [section]``."""
    if len(arguments) not in (1, 2):
        return 2
    for name in _local_page_names(
        arguments[0], arguments[1] if len(arguments) == 2 else None, os.environ
    ):
        print(name)
    return 0


def _view_option(arguments: list[str], plain: bool, notoc: bool) -> int:
    if _requested_page(arguments) is None:
        print("zman: -v requires [section] page or a page path", file=sys.stderr)
        return 2
    return _open_page(arguments, plain=plain, notoc=notoc)


def _manpage_option(arguments: list[str], plain: bool, notoc: bool) -> int:
    if len(arguments) != 1:
        print("zman: -m requires one manual page name", file=sys.stderr)
        return 2
    return _open_page(arguments, plain=plain, notoc=notoc)


def _keyword_option(
    arguments: list[str], plain: bool, notoc: bool, whole_word: bool = False
) -> int:
    if not arguments:
        option = "a word" if whole_word else "a keyword"
        flag = "-kw" if whole_word else "-k"
        print(f"zman: {flag} requires {option}", file=sys.stderr)
        return 2
    return _select_from_index(
        " ".join(arguments), whole_word=whole_word, plain=plain, notoc=notoc
    )


def main(argv: Optional[list[str]] = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] == "--_complete":
        return _complete(arguments[1:])
    if arguments and arguments[0] == "--zotman":
        return _fallback(arguments[1:])
    plain, notoc, arguments = _extract_flags(arguments)
    if arguments in (["-h"], ["--help"]):
        print(_usage(), end="")
        return 0
    if arguments in (["-V"], ["--version"], ["-v"]):
        print(f"zman {__version__}")
        return 0

    if not arguments:
        return _select_from_index(".", plain=plain, notoc=notoc)
    option, rest = arguments[0], arguments[1:]
    if option in ("-v", "--view"):
        return _view_option(rest, plain, notoc)
    if option in ("-m", "--manpage"):
        return _manpage_option(rest, plain, notoc)
    if option == "-kw":
        return _keyword_option(rest, plain, notoc, whole_word=True)
    if option in ("-k", "--keyword"):
        return _keyword_option(rest, plain, notoc)
    if option.startswith("-"):
        print(f"zman: unknown option: {option}", file=sys.stderr)
        print(_usage(), end="", file=sys.stderr)
        return 2
    return _open_page(arguments, plain=plain, notoc=notoc)

if __name__ == "__main__":
    raise SystemExit(main())
