"""Rendering for plain-text pages and a conservative subset of roff."""

from __future__ import annotations

import gzip
import re
from pathlib import Path


class UnsupportedPage(ValueError):
    """Raised when a page uses syntax this renderer cannot safely handle."""


_INLINE_ESCAPES = re.compile(
    r"\\(?:f\[[^]]+\]|f.|[\\&\-~ 0e]|\(.{2}|\[[^]]+\])"
)
_UNKNOWN_ESCAPE = re.compile(r"\\(?:[A-Za-z]|\(.{2}|\[[^]]+\])")
_NAMED_CHARS = {
    "em": "\u2014",
    "en": "\u2013",
    "bu": "*",
    "co": "(C)",
    "lq": '"',
    "rq": '"',
}
_MACROS_WITH_TEXT = {"B", "I", "SM", "SB", "BR", "BI", "IR", "RB", "RI"}
_SUPPORTED_MACROS = _MACROS_WITH_TEXT | {
    "TH", "SH", "SS", "P", "PP", "LP", "TP", "IP", "br", "sp",
    "nf", "fi", "RS", "RE", "EX", "EE", "Xr", "UR", "UE", "Lk", "Mt", "Pa",
}


def _decode_page(data: bytes) -> str:
    import locale

    encodings = [locale.getpreferredencoding(False), "utf-8", "cp1047", "latin-1"]
    for encoding in dict.fromkeys(encodings):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def read_page(path: Path) -> str:
    """Read a possibly compressed manual page as text."""
    data = path.read_bytes()
    suffix = path.suffix.lower()
    if suffix == ".gz":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError) as exc:
            raise UnsupportedPage(f"could not decompress {path}: {exc}") from exc
    elif suffix == ".bz2":
        try:
            import bz2
        except ImportError as exc:
            raise UnsupportedPage("bzip2 support is unavailable") from exc
        try:
            data = bz2.decompress(data)
        except (OSError, EOFError) as exc:
            raise UnsupportedPage(f"could not decompress {path}: {exc}") from exc
    elif suffix == ".xz":
        try:
            import lzma
        except ImportError as exc:
            raise UnsupportedPage("xz support is unavailable") from exc
        try:
            data = lzma.decompress(data)
        except (OSError, EOFError, lzma.LZMAError) as exc:
            raise UnsupportedPage(f"could not decompress {path}: {exc}") from exc
    return _decode_page(data)


def _inline(text: str) -> str:
    def replace(match: re.Match[str]) -> str:
        escape = match.group(0)
        if escape.startswith(r"\f"):
            return ""
        if escape == r"\&":
            return ""
        if escape == r"\-":
            return "-"
        if escape in (r"\ ", r"\~", r"\0"):
            return " "
        if escape == r"\e":
            return "\\"
        if escape == r"\\":
            return "\\"
        if escape.startswith(r"\("):
            return _NAMED_CHARS.get(escape[2:], "")
        if escape.startswith(r"\["):
            name = escape[2:-1]
            if name in _NAMED_CHARS:
                return _NAMED_CHARS[name]
            raise UnsupportedPage(f"unsupported roff character escape: {escape}")
        return escape

    result = _INLINE_ESCAPES.sub(replace, text)
    unknown = _UNKNOWN_ESCAPE.search(result)
    if unknown:
        raise UnsupportedPage(f"unsupported roff escape: {unknown.group(0)}")
    if r"\*" in result:
        raise UnsupportedPage("roff string references are not supported")
    return result


def _arguments(text: str) -> str:
    return text.strip().strip('"')


def render_page(text: str) -> str:
    """Render a plain-text page or common man macros to terminal-friendly text."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x85", "\n")
    if not text.strip():
        raise UnsupportedPage("the manual page is empty")

    # Cat pages use backspace overstrikes for emphasis; keep the visible glyph.
    if not any(line.startswith((".", "'")) for line in text.splitlines()):
        plain = re.sub(r".\x08", "", text)
        plain = plain.replace("\x08", "")
        return plain.rstrip() + "\n"

    output: list[str] = []
    indent = 0
    pending_tag = False
    for line in text.splitlines():
        if line.startswith((".", "'")):
            command = line[1:].strip()
            if not command:
                output.append("")
                continue
            parts = command.split(None, 1)
            macro = parts[0]
            argument = parts[1] if len(parts) == 2 else ""
            if macro not in _SUPPORTED_MACROS:
                raise UnsupportedPage(f"unsupported roff macro: .{macro}")

            if macro in {"TH", "nf", "fi", "EX", "EE"}:
                continue
            if macro == "Xr":
                reference = _arguments(argument).split()
                if len(reference) >= 2:
                    output.append(f"{reference[0]}({reference[1]})")
            elif macro == "UR":
                url = _inline(_arguments(argument))
                if url:
                    output.append(url)
            elif macro == "Lk":
                link = _arguments(argument).split(None, 1)
                if link:
                    output.append(
                        f"{link[1]} ({link[0]})" if len(link) > 1 else link[0]
                    )
            elif macro in {"Mt", "Pa"}:
                value = _inline(_arguments(argument))
                if value:
                    output.append(value)
            elif macro == "UE":
                continue
            if macro in {"SH", "SS"}:
                heading = _inline(_arguments(argument))
                if output and output[-1]:
                    output.append("")
                output.extend((heading.upper(), ""))
            elif macro in {"P", "PP", "LP", "sp", "br"}:
                if output and output[-1]:
                    output.append("")
            elif macro == "TP":
                pending_tag = True
            elif macro == "IP":
                label = _inline(_arguments(argument))
                if label:
                    output.append(f"{' ' * (indent * 4)}{label}")
                pending_tag = True
            elif macro == "RS":
                indent += 1
            elif macro == "RE":
                indent = max(0, indent - 1)
            elif macro in _MACROS_WITH_TEXT:
                value = _inline(_arguments(argument))
                if value:
                    output.append(f"{' ' * (indent * 4)}{value}")
            continue

        value = _inline(line)
        if pending_tag:
            output.append(f"{' ' * (indent * 4)}{value}")
            pending_tag = False
        elif value:
            output.append(f"{' ' * (indent * 4)}{value}")
        elif output and output[-1]:
            output.append("")

    rendered = "\n".join(output).rstrip()
    if not rendered:
        raise UnsupportedPage("the manual page contains no printable text")
    return rendered + "\n"
