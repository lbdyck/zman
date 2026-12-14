"""Rendering for plain-text pages and a conservative subset of roff."""

from __future__ import annotations

import gzip
import os
import re
import shutil
import textwrap
from pathlib import Path
from typing import Optional


class UnsupportedPage(ValueError):
    """Raised when a page uses syntax this renderer cannot safely handle."""


_INLINE_ESCAPES = re.compile(
    r"\\(?:f\[[^]]+\]|f.|[mM](?:\[[^]]*\]|.)|s(?:\[[+-]?\d+\]|\(\d{2}|[+-]?\d+)|[\\&\-~ 0euda]|\(.{2}|\[[^]]+\])"
)
_STRING_REFERENCE = re.compile(r"\\\*(?:\((?P<short>.{2})|\[(?P<long>[^]]+)\])")
_UNKNOWN_ESCAPE = re.compile(r"\\(?:[A-Za-z]|\(.{2}|\[[^]]+\])")
_ROFF_REGISTER_REFERENCE = re.compile(r"\\n(?:\(.{2}|\[[^]]+\]|[A-Za-z0-9])")
_DELIMITED_ESCAPES = {"h", "v", "w", "l", "L", "D", "X", "o", "b"}
_NAMED_CHARS = {
    "em": "\u2014",
    "en": "\u2013",
    "bu": "*",
    "co": "(C)",
    "aq": "'",
    "lq": '"',
    "rq": '"',
}
_MACROS_WITH_TEXT = {"B", "I", "SM", "SB", "BR", "BI", "IR", "RB", "RI", "Sy"}
_SUPPORTED_MACROS = _MACROS_WITH_TEXT | {
    "TH", "SH", "SS", "P", "PP", "LP", "TP", "IP", "br", "sp", "it",
    "nf", "fi", "RS", "RE", "EX", "EE", "Xr", "UR", "UE", "Lk", "Mt", "Pa",
    "ad", "na", "hy", "nh", "in", "ti", "ft", "ps", "Vb", "Ve", "IX", "URL",
    "MT", "ME", "SY", "Sy", "YS", "OP", "Op", "TQ", "MR", "Sh", "Ss",
    "Dd", "Dt", "Os", "Nm", "Nd", "Fl", "Ar",
    "HP", "de", "de1", "am", "am1", "ig", "..", "if", "ie", "el", "ds",
    "as", "pc", "PD", "rm", "rr", "nr", "tr",
}


def _delimited_argument_end(text: str, start: int, delimiter: str) -> Optional[int]:
    index = start
    while index < len(text):
        if text[index] == "\\":
            if index + 1 >= len(text):
                return None
            escape = text[index + 1]
            if escape in _DELIMITED_ESCAPES and index + 2 < len(text):
                nested_delimiter = text[index + 2]
                nested_end = _delimited_argument_end(
                    text, index + 3, nested_delimiter
                )
                if nested_end is not None:
                    index = nested_end + 1
                    continue
            index += 2
            continue
        if text[index] == delimiter:
            return index
        index += 1
    return None


def _strip_roff_control_escapes(text: str) -> str:
    result: list[str] = []
    index = 0
    while index < len(text):
        if text[index] != "\\":
            result.append(text[index])
            index += 1
            continue
        if index + 1 < len(text) and text[index + 1] == "\\":
            result.extend(text[index : index + 2])
            index += 2
            continue
        if index + 1 < len(text) and text[index + 1] == "p":
            result.append("\n")
            index += 2
            continue
        if index + 2 < len(text) and text[index + 1] in {"h", "X"}:
            end = _delimited_argument_end(text, index + 3, text[index + 2])
            if end is not None:
                index = end + 1
                continue
        result.append(text[index])
        index += 1
    return "".join(result)


def _decode_page(data: bytes) -> str:
    import locale

    if b"\x15" in data and b"\x0a" not in data:
        encodings = ["cp1047", locale.getpreferredencoding(False), "utf-8", "latin-1"]
    else:
        encodings = ["utf-8", locale.getpreferredencoding(False), "cp1047", "latin-1"]

    decoded: list[tuple[int, str]] = []
    for encoding in dict.fromkeys(encodings):
        try:
            text = data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
        printable = sum(
            char.isprintable() or char in "\r\n\t"
            for char in text
        )
        score = printable * 10 // max(1, len(text))
        if re.search(r"(?m)^\.(TH|SH|SS|B|PP|nf|fi|EX|EE)\b", text):
            score += 20
        if encoding == "cp1047" and b"\x15" in data and b"\x0a" not in data:
            score += 40
        decoded.append((score, text))
    if decoded:
        return max(decoded, key=lambda item: item[0])[1]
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


def _inline(text: str, strings: Optional[dict[str, str]] = None) -> str:
    escaped_backslash = "\ue000"
    while escaped_backslash in text or (
        strings and any(escaped_backslash in value for value in strings.values())
    ):
        escaped_backslash += "\ue000"
    text = text.replace(r"\\", escaped_backslash)
    if strings:
        text = _STRING_REFERENCE.sub(
            lambda match: strings.get(
                match.group("short") or match.group("long"), match.group(0)
            ),
            text,
        )
    text = text.replace(r"\\", escaped_backslash)
    text = _strip_roff_control_escapes(text)

    def replace(match: re.Match[str]) -> str:
        escape = match.group(0)
        if escape.startswith(r"\f"):
            return ""
        if escape.startswith((r"\m", r"\M")):
            return ""
        if escape.startswith(r"\s"):
            return ""
        if escape == r"\&":
            return ""
        if escape == r"\-":
            return "-"
        if escape in (r"\ ", r"\~", r"\0"):
            return " "
        if escape in (r"\u", r"\d"):
            return ""
        if escape == r"\a":
            return " "
        if escape in (r"\e", r"\\"):
            return escaped_backslash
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
    return result.replace(escaped_backslash, "\\")


def _roff_condition(condition: str) -> bool:
    negate = condition.startswith("!")
    value = condition[1:] if negate else condition
    if value in {"n", r"\n(.i"}:  # zman renders for a terminal device
        result = True
    elif value in {"t", r"\n(.g", "0"}:
        result = False
    elif value == "1":
        result = True
    elif _ROFF_REGISTER_REFERENCE.fullmatch(value):
        result = False
    elif re.search(r"[:&=<>]", value) or value.startswith("("):
        try:
            result = _roff_expression(value)
        except ValueError as exc:
            raise UnsupportedPage(f"unsupported roff condition: {condition}") from exc
    else:
        raise UnsupportedPage(f"unsupported roff condition: {condition}")
    return not result if negate else result


def _roff_expression(expression: str) -> bool:
    expression = _ROFF_REGISTER_REFERENCE.sub("0", expression)
    expression = expression.strip()

    while expression.startswith("(") and expression.endswith(")"):
        depth = 0
        wraps_expression = True
        for index, character in enumerate(expression):
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth == 0 and index != len(expression) - 1:
                    wraps_expression = False
                    break
                if depth < 0:
                    raise ValueError("unbalanced parentheses")
        if depth != 0:
            raise ValueError("unbalanced parentheses")
        if not wraps_expression:
            break
        expression = expression[1:-1].strip()

    def split_top_level(operators: tuple[str, ...]) -> Optional[tuple[str, str, str]]:
        depth = 0
        index = 0
        while index < len(expression):
            character = expression[index]
            if character == "(":
                depth += 1
            elif character == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError("unbalanced parentheses")
            elif depth == 0:
                operator = next(
                    (item for item in operators if expression.startswith(item, index)),
                    None,
                )
                if operator:
                    return (
                        expression[:index].strip(),
                        operator,
                        expression[index + len(operator) :].strip(),
                    )
            index += 1
        if depth:
            raise ValueError("unbalanced parentheses")
        return None

    for operators in ((":",), ("&",)):
        split = split_top_level(operators)
        if split:
            left, operator, right = split
            left_value = _roff_expression(left)
            right_value = _roff_expression(right)
            return left_value or right_value if operator == ":" else left_value and right_value

    comparison = split_top_level((">=", "<=", "==", "!=", "=", ">", "<"))
    if comparison:
        left, operator, right = comparison
        if not re.fullmatch(r"[+-]?\d+", left) or not re.fullmatch(r"[+-]?\d+", right):
            raise ValueError("non-numeric comparison")
        left_number = int(left)
        right_number = int(right)
        return {
            "==": left_number == right_number,
            "=": left_number == right_number,
            "!=": left_number != right_number,
            ">=": left_number >= right_number,
            "<=": left_number <= right_number,
            ">": left_number > right_number,
            "<": left_number < right_number,
        }[operator]

    if not re.fullmatch(r"[+-]?\d+", expression):
        raise ValueError("invalid numeric expression")
    return int(expression) != 0


def _arguments(text: str) -> str:
    return text.strip().strip('"')


def _font_arguments(text: str) -> list[str]:
    arguments: list[str] = []
    current: list[str] = []
    quoted = False
    index = 0
    while index < len(text):
        character = text[index]
        if character == "\\" and index + 1 < len(text):
            current.extend(text[index : index + 2])
            index += 2
            continue
        if character == '"':
            quoted = not quoted
        elif character.isspace() and not quoted:
            if current:
                arguments.append("".join(current))
                current = []
        else:
            current.append(character)
        index += 1
    if quoted:
        raise UnsupportedPage("unterminated quoted roff macro argument")
    if current:
        arguments.append("".join(current))
    return arguments


def _continued_line_start(line: str) -> Optional[int]:
    line = line.rstrip()
    if not line.endswith(r"\c"):
        return None
    index = len(line) - 2
    backslashes = 0
    while index >= 0 and line[index] == "\\":
        backslashes += 1
        index -= 1
    return len(line) - 2 if backslashes % 2 else None


def _join_continued_lines(text: str) -> list[str]:
    lines: list[str] = []
    pending = ""
    continuing = False
    for line in text.splitlines():
        if continuing:
            line = pending + line
            pending = ""
            continuing = False
        end = _continued_line_start(line)
        if end is not None:
            pending = line[:end]
            continuing = True
        else:
            lines.append(line)
    if continuing:
        lines.append(pending)
    return lines


def _tbl_macro(line: str) -> tuple[Optional[str], str]:
    if not line.startswith((".", "'")):
        return None, ""
    command = line[1:].strip()
    if not command:
        return None, ""
    parts = command.split(None, 1)
    return parts[0], parts[1] if len(parts) == 2 else ""


def _flatten_tbl_tables(lines: list[str]) -> list[str]:
    flattened: list[str] = []
    index = 0
    while index < len(lines):
        macro, options = _tbl_macro(lines[index])
        if macro != "TS":
            flattened.append(lines[index])
            index += 1
            continue

        end = index + 1
        while end < len(lines) and _tbl_macro(lines[end])[0] != "TE":
            end += 1
        if end == len(lines):
            flattened.extend(lines[index:])
            break

        delimiter = "\t"
        if options:
            option_line = options
        elif index + 1 < end and lines[index + 1].rstrip().endswith(";"):
            option_line = lines[index + 1].strip()
            index += 1
        else:
            option_line = ""
        tab_option = re.search(r"tab\((.)\)", option_line)
        if tab_option:
            delimiter = tab_option.group(1)

        in_format = True
        for table_line in lines[index + 1 : end]:
            table_macro, _ = _tbl_macro(table_line)
            if table_macro == "T&":
                in_format = True
                continue
            if in_format:
                if table_line.rstrip().endswith("."):
                    in_format = False
                continue
            if re.fullmatch(r"\s*(?:_+|=+|-+)\s*", table_line):
                continue
            cells = table_line.split(delimiter)
            cells = [cell for cell in cells if cell.strip() not in {"", r"\^"}]
            if cells:
                flattened.append("  ".join(cells))
        index = end + 1
    return flattened


def _split_roff_command(command: str) -> tuple[str, str]:
    parts = command.split(None, 1)
    macro = parts[0]
    argument = parts[1] if len(parts) == 2 else ""
    if macro.endswith(r"\{") or macro.endswith("\\{\\"):
        macro = macro[:-3] if macro.endswith("\\{\\") else macro[:-2]
        argument = r"\{" + (f" {argument}" if argument else "")
    return macro, argument


def _split_roff_conditional_closers(lines: list[str]) -> list[str]:
    result: list[str] = []
    for line in lines:
        match = re.fullmatch(r"([.'].*?)\s*\\\}\s*", line)
        if match and match.group(1)[1:].strip():
            command = match.group(1)[1:].strip()
            if not command.startswith(r"\}"):
                result.extend((match.group(1), r".\}"))
                continue
        result.append(line)
    return result


def _render_width() -> int:
    """Return the wrap width: ``MANWIDTH`` if valid, else the terminal width."""
    manwidth = os.environ.get("MANWIDTH", "").strip()
    if manwidth.isdigit() and int(manwidth) > 0:
        return max(20, int(manwidth))
    return max(20, shutil.get_terminal_size((80, 24)).columns - 1)


def render_page(text: str) -> str:
    """Render a plain-text page or common man macros to terminal-friendly text."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x85", "\n")
    if not text.strip():
        raise UnsupportedPage("the manual page is empty")
    lines = _split_roff_conditional_closers(
        _flatten_tbl_tables(_join_continued_lines(text))
    )

    # Cat pages use backspace overstrikes for emphasis; keep the visible glyph.
    if not any(line.startswith((".", "'")) for line in lines):
        plain = re.sub(r".\x08", "", "\n".join(lines))
        plain = plain.replace("\x08", "")
        return plain.rstrip() + "\n"

    output: list[str] = []
    indent = 0
    pending_tag = False
    tag_indent: Optional[int] = None
    paragraph = ""
    paragraph_indent = 0
    width = _render_width()

    def flush_paragraph() -> None:
        nonlocal paragraph
        if not paragraph:
            return
        available_width = max(1, width - paragraph_indent)
        wrapped = textwrap.wrap(
            paragraph,
            width=available_width,
            initial_indent=" " * paragraph_indent,
            subsequent_indent=" " * paragraph_indent,
            break_long_words=False,
            break_on_hyphens=False,
        )
        output.extend(wrapped or [""])
        paragraph = ""

    def add_text(value: str) -> None:
        nonlocal paragraph, paragraph_indent, pending_tag, tag_indent
        pieces = value.split("\n")
        for index, piece in enumerate(pieces):
            if index:
                flush_paragraph()
                if piece:
                    output.append(piece)
                continue
            normalized = piece.strip()
            if normalized:
                if pending_tag:
                    flush_paragraph()
                    tag_indent = indent * 4
                    available_width = max(1, width - tag_indent)
                    output.extend(
                        textwrap.wrap(
                            normalized,
                            width=available_width,
                            initial_indent=" " * tag_indent,
                            subsequent_indent=" " * tag_indent,
                            break_long_words=False,
                            break_on_hyphens=False,
                        )
                    )
                    tag_indent += 4
                    pending_tag = False
                else:
                    next_indent = tag_indent if tag_indent is not None else indent * 4
                    if paragraph and paragraph_indent != next_indent:
                        flush_paragraph()
                    paragraph_indent = next_indent
                    paragraph = f"{paragraph} {normalized}".strip()
            if index < len(pieces) - 1:
                flush_paragraph()

    def add_blank_line() -> None:
        flush_paragraph()
        if output and output[-1]:
            output.append("")

    strings: dict[str, str] = {}
    previous_condition: Optional[bool] = None
    skipping_definition = False
    in_verbatim = False
    in_nofill = False
    conditional_blocks: list[bool] = []
    for line in lines:
        if skipping_definition:
            if line.strip() == "..":
                skipping_definition = False
            continue
        if in_verbatim:
            if line.startswith((".", "'")):
                macro, _ = _split_roff_command(line[1:].strip())
                if macro == "Ve":
                    in_verbatim = False
                    continue
            if all(conditional_blocks):
                output.append(_inline(line, strings))
            continue
        if line.startswith((".", "'")):
            command = line[1:].strip()
            if not command:
                output.append("")
                continue
            macro, argument = _split_roff_command(command)
            if macro.startswith(r"\}"):
                if conditional_blocks:
                    conditional_blocks.pop()
                continue
            if macro.startswith(r"\{"):
                conditional_blocks.append(all(conditional_blocks))
                continue
            if macro == r"\"":
                continue
            if macro in {"de", "de1", "am", "am1", "ig"}:
                skipping_definition = True
                continue
            if macro in {"if", "ie", "el"}:
                parent_active = all(conditional_blocks)
                conditional = argument.split(None, 1)
                if macro == "el":
                    should_render = parent_active and previous_condition is False
                    previous_condition = None
                    action = argument
                else:
                    if not conditional:
                        continue
                    action = conditional[1] if len(conditional) > 1 else ""
                    should_render = (
                        _roff_condition(conditional[0]) if parent_active else False
                    )
                    previous_condition = should_render if macro == "ie" else None
                if action.startswith(r"\{"):
                    conditional_blocks.append(should_render)
                    continue
                if not parent_active:
                    continue
                if not should_render or not action:
                    continue
                if action.startswith((".", "'")):
                    command = action[1:].strip()
                    macro, argument = _split_roff_command(command)
                else:
                    output.append(_inline(action, strings))
                    continue
            if not all(conditional_blocks):
                continue
            if macro not in _SUPPORTED_MACROS:
                raise UnsupportedPage(f"unsupported roff macro: .{macro}")

            if macro in {"ds", "as"}:
                definition = argument.split(None, 1)
                if len(definition) == 2:
                    name, value = definition
                    strings[name] = (
                        strings.get(name, "") + _inline(value, strings)
                        if macro == "as"
                        else _inline(value, strings)
                    )
                continue
            if macro in {
                "pc", "PD", "rm", "rr", "nr", "tr", "it", "ps",
                "Dd", "Dt", "Os",
            }:
                continue
            if macro == "TH":
                continue
            if macro in {"nf", "EX"}:
                flush_paragraph()
                in_nofill = True
                continue
            if macro in {"fi", "EE"}:
                flush_paragraph()
                in_nofill = False
                continue
            if macro == "Vb":
                flush_paragraph()
                in_verbatim = True
                continue
            if macro == "Ve":
                continue
            if macro in {"Xr", "MR"}:
                reference = _arguments(argument).split()
                if len(reference) >= 2:
                    punctuation = "".join(reference[2:])
                    add_text(f"{reference[0]}({reference[1]}){punctuation}")
            elif macro == "UR":
                url = _inline(_arguments(argument))
                if url:
                    add_text(url)
            elif macro == "Lk":
                link = _arguments(argument).split(None, 1)
                if link:
                    flush_paragraph()
                    add_text(
                        f"{link[1]} ({link[0]})" if len(link) > 1 else link[0]
                    )
                    flush_paragraph()
            elif macro in {"Mt", "Pa", "URL", "MT"}:
                value = _inline(_arguments(argument), strings)
                if value:
                    add_text(value)
            elif macro == "UE":
                continue
            if macro in {"SH", "SS", "Sh", "Ss"}:
                flush_paragraph()
                heading = _inline(_arguments(argument), strings)
                if output and output[-1]:
                    output.append("")
                output.extend((heading.upper(), ""))
                tag_indent = None
            elif macro in {"P", "PP", "LP", "sp", "br", "HP", "YS"}:
                add_blank_line()
            elif macro in {"TP", "TQ"}:
                flush_paragraph()
                pending_tag = True
            elif macro == "IP":
                flush_paragraph()
                label = _inline(_arguments(argument), strings)
                if label:
                    tag_indent = indent * 4
                    output.extend(
                        textwrap.wrap(
                            label,
                            width=max(1, width - tag_indent),
                            initial_indent=" " * tag_indent,
                            subsequent_indent=" " * tag_indent,
                            break_long_words=False,
                            break_on_hyphens=False,
                        )
                    )
                    tag_indent += 4
            elif macro == "RS":
                flush_paragraph()
                indent += 1
            elif macro == "RE":
                flush_paragraph()
                indent = max(0, indent - 1)
                tag_indent = None
            elif macro in _MACROS_WITH_TEXT:
                if macro in {"BR", "BI", "IR", "RB", "RI"}:
                    value = "".join(
                        _inline(part, strings) for part in _font_arguments(argument)
                    )
                else:
                    value = _inline(_arguments(argument), strings)
                if value:
                    add_text(value)
            elif macro in {"Nm", "Nd", "Fl", "Ar"}:
                value = _inline(_arguments(argument), strings)
                if macro == "Nd":
                    value = f"- {value}" if value else "-"
                elif macro == "Fl":
                    value = f"-{value}" if value else "-"
                if value:
                    add_text(value)
            elif macro == "SY":
                flush_paragraph()
                value = _inline(_arguments(argument), strings)
                if value:
                    add_text(value)
            elif macro in {"OP", "Op"}:
                parts = _font_arguments(argument)
                if parts:
                    nested_macro = None
                    rendered_parts: list[str] = []
                    for part in parts:
                        if part in {"Fl", "Ar", "Nm", "Pa"}:
                            nested_macro = part
                            continue
                        rendered = _inline(part, strings)
                        if nested_macro == "Fl":
                            rendered = f"-{rendered}" if rendered else "-"
                        rendered_parts.append(rendered)
                        nested_macro = None
                    value = " ".join(rendered_parts)
                    add_text(f"[{value}]")
            continue

        if not all(conditional_blocks):
            continue
        value = _inline(line, strings)
        if in_nofill:
            prefix = " " * (tag_indent if tag_indent is not None else indent * 4)
            output.append(f"{prefix}{value}" if value else "")
            continue
        if value:
            if re.search(r"\s{2,}", value):
                flush_paragraph()
                add_text(value)
                flush_paragraph()
            else:
                add_text(value)
        else:
            add_blank_line()

    if conditional_blocks and not all(conditional_blocks):
        raise UnsupportedPage("unterminated roff conditional block")
    flush_paragraph()
    rendered = "\n".join(output).rstrip()
    if not rendered:
        raise UnsupportedPage("the manual page contains no printable text")
    return rendered + "\n"
