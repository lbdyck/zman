# zman

A small, dependency-free Python manual-page viewer for z/OS UNIX. It is an
independent CLI implementation inspired by [Qman](https://github.com/plp13/qman),
not a port of its C source or its interactive terminal UI.

The `zman` and `man` commands render plain-text pages and a useful subset of
roff man-page macros. If a request cannot be handled locally, zman runs
`zotman` with the original arguments. This lets z/OS Open Tools handle pages
that need its formatter or database.

## Install without pip

Requires Python 3.9 or newer. The installer uses only the Python standard
library:

```sh
python3 install.py
```

The default prefix is `/usr/local`. To install to a user-writable prefix, run
`python3 install.py --prefix "$HOME/.local"` or set `PREFIX`. The installer
copies the Python modules, creates executable `zman` and `man` launchers, and
installs `zman.1`. If `chtag` is available, it tags installed files as
ISO8859-1. Ensure the prefix's `bin` directory is on `PATH` and `zotman` is on
`PATH` for fallback handling. For a non-default prefix, include its
`share/man` directory in `MANPATH` to find the installed page.

The `man` launcher may replace the usual `man` command when first on `PATH`;
it invokes `zotman` whenever it cannot render a request.

## z/OS USS

The Git attributes keep source and documentation files in LF format and encode
the working tree as ISO8859-1. The installer uses `chtag` to tag installed
launchers, Python modules, and the man page when `chtag` is available. If the
installer reports that `chtag` is missing, tag the installed files manually:

```sh
prefix=/usr/local
for file in "$prefix/bin/zman" "$prefix/bin/man" "$prefix/share/man/man1/zman.1"; do
    chtag -tc ISO8859-1 "$file"
done
find "$prefix/lib/zman/zman" -type f -name '*.py' -exec chtag -tc ISO8859-1 {} \;
```

Install the zopen `man-db` package and run `mandb` to index the installed
manual page. The page is installed under `share/man/man1`.

## Use

```sh
zman
zman -v git
zman -m printf
zman -k printf
zman -kw print
zman printf
zman 1 printf
zman ./my-command.1
./src/zman/zmanp.py --version
```

For a simple page name, `zman -m xx` and `zman xx` display the same page.
`-m` explicitly requests one page name (or path); the positional form also
supports a section, as in `zman 1 xx`. `man` is an alias for `zman`.
Use `zman -v [section] page` to require zman's local interactive viewer without
falling back to zotman; it reports an error if the page cannot be rendered
locally. The normal `zman page` form still falls back when needed.

With no page, zman runs a separate `man -k .` command and opens an interactive
list of available pages; it skips its own `man` launcher and tries `zotman -k`
if the separate command is unavailable or returns unusable output. If neither
command returns parseable results, zman indexes local manual pages by their
`NAME` sections. Use `-k keyword` to list pages containing the keyword, or
`-kw word` to match a whole word in a page name or description. Use `-m page`
to display a page. While viewing a page, press `c` (shown as `c: Build command`)
or F2 to open the command-entry field pinned above it. Type a command while
scrolling the page, press Enter, and choose Execute or Cancel. Commands run
only after selecting
Execute and are split into arguments without shell expansion or shell operators.
Esc in command entry returns to the page; `q` or Esc closes the page.
The list supports type-to-filter, `/` to find, Ctrl+N/Ctrl+P to move between
find matches, and F1 for an interactive tutorial. The interface uses terminal
colors when available and falls back to monochrome attributes otherwise.

Page lookup uses `MANPATH` when set, then checks the common locations
`/usr/share/man`, `/usr/local/share/man`, `/usr/man`, and `/usr/local/man`.
Plain, gzip, bzip2, and xz-compressed pages are supported when the corresponding
Python standard-library codec is available.

Requests that are not supported locally and pages with unsupported roff
constructs are passed through to `zotman`. If `zotman` is not installed, zman
prints an error and exits with status 127.

The page viewer supports pager-style scrolling, a table of contents, navigation
history, incremental in-page search, and keyboard-openable links to manual
pages, URLs, email addresses, and existing local paths. Press `h` in the viewer
for its key reference; use Tab and Shift+Tab to focus links and Enter to open
one.

The page viewer, page-selection screen, and command-entry screen require Python
with the standard-library `curses` module.

## Development

Run the test suite without installing the project:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

The project's `pyproject.toml` also supports package builds for environments
that use pip, but pip is not required to install or run the program.
