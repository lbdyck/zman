# Changelog

## 2.3.2

### Changed
- Refactored manual-directory discovery and CLI option dispatch into focused
  helpers without changing supported command behavior.

## 2.3.1

### Fixed
- The installer checks that the prefix is writable before changing anything and
  reports a read-only file system with a `--prefix` suggestion instead of a
  traceback. Cleanup no longer reports removals that failed.

### Changed
- Package metadata uses an SPDX license expression (`MIT`) and
  `license-files`, and requires `setuptools>=77`.

## 2.3.0

### Changed
- The command-entry box uses terminal line-drawing borders and places the cursor
  in the entry field.
- Command entry indicates hidden text and keeps cursor movement aligned with
  wide and combining characters.
- Command review displays the parsed program and arguments in a scrollable
  preview before execution.

## 2.2.0

### Added
- Bash and Zsh completions for zman/man options and local page names.
- Local keyword search through NAME, SYNOPSIS, and DESCRIPTION content, with
  direct page-name and description matches ranked first.
- Rendering for common mandoc synopsis and reference macros (`.SY`, `.YS`,
  `.OP`, `.TQ`, and `.MR`), covered by an additional real-format fixture.

## 2.1.0

### Changed
- Global `--plain`, `--notoc`, and `-ntc` handling is centralized in
  `_extract_flags()`; the duplicated `notoc` branches and an unreachable second
  `--zotman` check were removed.
- Page lookup resolves `man<section>/name.<section>[.gz|.bz2|.xz]` directly
  instead of listing every manual directory for every request; other layouts
  (such as `man1p`) are still scanned.
- The local keyword index reads each page's NAME section instead of rendering
  the whole page.
- `command_viewer.py` is split into `page_model.py` (document model),
  `viewer_draw.py` (curses drawing), and the viewer loop.
- The version is single-sourced from `zman.__version__`.

### Added
- The installer reports each step: directories created, files installed or
  updated (with mode), stale files removed, tagging results, and next steps.
  `--uninstall` lists what was removed or not found.
- Automatic plain output when standard input or output is not a terminal, so
  `man page | less` and scripts no longer start curses.
- `MANWIDTH` support for the rendered page width.
- Installer: `--uninstall`, `--destdir`/`DESTDIR`, removal of stale modules on
  reinstall, and a warning (not a traceback) when `chtag` fails.
- GitHub Actions workflow running the tests on Python 3.9, 3.12, and 3.13, plus
  `ruff` and `mypy`.
- Project URLs, classifiers, and keywords in `pyproject.toml`.

### Fixed
- Running a command from the viewer's command builder now ends zman, even when
  the page was opened from the `-k` or no-argument page list, so the command's
  output stays visible instead of being cleared when the list reappears.
- Helper commands (`man -w`, `man -k`, `zotman`) now time out after 60 seconds
  and decode output with replacement, so a hung or mis-encoded helper cannot
  freeze zman or raise `UnicodeDecodeError`.

### Security
- The viewer opens only manual-page, `http`, `https`, and `mailto` links. Local
  path links are reported in the status line and are never opened.

## 2.0.12

Earlier releases are described in the Git history.
