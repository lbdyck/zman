# zman

A small, dependency-free Python manual-page viewer for z/OS UNIX. It is an
independent CLI implementation inspired by [Qman](https://github.com/plp13/qman),
not a port of its C source or its interactive terminal UI.

The `zman` and `man` commands render plain-text pages and a useful subset of
roff man-page macros. Page requests use zman's local interactive viewer by
default. If a local page file cannot be resolved, zman retrieves the page from
z/OS Open Tools (`zotman`) and displays it in the local viewer. Use `--zotman`
to delegate a request directly.
The local renderer joins wrapped source lines into paragraphs, keeps inline
formatting macros in the same paragraph, and wraps text to the terminal width.
It supports common groff and mandoc constructs, including `.SY`/`.YS`,
`.OP`/`.Op`, `.TQ`, and `.MR`.
The interactive viewer colorizes the name and description, section headings,
options, and command names when the terminal supports colors, and retains text
emphasis otherwise. Inline bold/italic styling is not fully reproduced. Use
`--zotman` for the system's full man-page formatting.

## Install without pip

Requires Python 3.9 or newer. The installer uses only the Python standard
library:

```sh
python3 install.py
```

The default prefix is `/usr/local`. To install to a user-writable prefix, run
`python3 install.py --prefix "$HOME/.local"` or set `PREFIX`. The installer
copies the Python modules (removing modules left by an earlier release),
creates executable `zman` and `man` launchers, and installs `zman.1` plus Bash
and Zsh completions. It reports each step as it goes. If `chtag` is available,
it tags installed files as ISO8859-1; a tagging failure is reported as a
warning. Use `--destdir DIR`
(or `DESTDIR`) to stage the
installation under another root, and `--uninstall` to remove an installation.
Ensure the prefix's `bin` directory is on `PATH` and `zotman` is on
`PATH` for explicit delegation and keyword indexing. zman automatically
searches the installed prefix's `share/man` and the adjacent `share/man`
directory. `MANPATH` adds colon-separated manual-page roots (or
semicolon-separated roots on systems where `os.pathsep` is `;`) to those
installed directories and the standard system directories listed below.
MANPATH entries containing `%L` are expanded using the active message locale,
with the `C` locale also searched as a fallback.

The `man` launcher may replace the usual `man` command when first on `PATH`;
it uses zman's local viewer by default.
If `man` still resolves to another command, put the install prefix's `bin`
directory first on `PATH` and clear the shell's command hash (for example,
with `hash -r`).
Bash completion is installed under `share/bash-completion/completions`; source
that file from your shell startup if the directory is not already searched.
Zsh completion is installed under `share/zsh/site-functions`; for a custom
prefix, add that directory to `fpath` before running `compinit`. Completions
include options and locally installed manual-page names.

## z/OS UNIX

The Git attributes keep source and documentation files in LF format and encode
the working tree as ISO8859-1. The installer uses `chtag` to tag installed
launchers, Python modules, the man page, and completions when `chtag` is
available. If the
installer reports that `chtag` is missing, tag the installed files manually:

```sh
prefix=/usr/local
for file in "$prefix/bin/zman" "$prefix/bin/man" "$prefix/share/man/man1/zman.1" \
    "$prefix/share/bash-completion/completions/zman" \
    "$prefix/share/zsh/site-functions/_zman"; do
    chtag -tc ISO8859-1 "$file"
done
find "$prefix/lib/zman/zman" -type f -name '*.py' -exec chtag -tc ISO8859-1 {} \;
```

Install the zopen `man-db` package and run `mandb` to index the installed
manual page. The page is installed under `share/man/man1`.

### Enable MAN pages

Copy `EPH.SEPHSAMP(EPHWP00)` to `SYS1.PARMLIB`. In the copied member, change
`DSN=EPH.SEPHTAB` to use the high-level qualifier for these datasets on your
SYSRES.

## Use

```sh
zman
zman printf
zman -v printf
zman -m printf
zman --plain printf
zman --notoc printf
zman -ntc printf
zman -k printf
zman -kw print
zman --zotman printf
zman 1 printf
zman ./my-command.1
./src/zman/zmanp.py --version
```

`man` is an alias for `zman`.

With no arguments, `zman` opens an interactive list of available pages. It
tries a separate `man -k .` command first, then `zotman -k`, and finally scans
local manual pages if those commands return no usable results. In 3270/dumb
terminals and local z/OS sessions without an SSH terminal, it prints the
matching page list instead of starting the curses selector.

**`-v, --view [section] page`** opens a page in zman's local interactive viewer.
This is also the default for ordinary page requests. If local lookup cannot
resolve a page file, zman retrieves formatted output from zotman and opens it
in the viewer. Unsupported syntax in a resolved local file is reported.

**`-m, --manpage page`** displays one named page or an explicit page path.
For a simple name, `zman -m manpage` and `zman manpage` display the same page.
Use `-m` when explicitly requesting one page or path.

**`--plain [section] page`** prints the rendered page directly, without opening
the interactive viewer. It is also selected automatically in 3270/dumb
terminals, local z/OS sessions without an SSH terminal, and whenever standard
input or output is not a terminal (for example `zman printf | less`). Combine
it with `-k` or `-kw` to print matching page names and descriptions without a
selector.

**`--notoc, -ntc [section] page`** opens the page without adding the interactive
table of contents. Section navigation with `t` remains available.

**`-k, --keyword keyword`** opens a selectable list of pages matching the
keyword in the page name or description. In plain mode, matches are printed
one per line; run `zman [section] page` to display a result.

**`-kw word`** opens a selectable list where the whole word matches the page
name or description.

When external `man -k` and `zotman -k` results are unavailable, local keyword
search also checks each page's NAME, SYNOPSIS, and DESCRIPTION sections.
Results are ordered with exact and partial name matches before description and
body matches.

**`[section] page`** is the positional page form. The section is optional;
`zman manpage` displays the page named `manpage`, and `zman 1 manpage` selects
section 1. `zman xx` works the same way for a page named `xx`.

**`-h, --help`** displays command usage and exits.

**`-V, --version`** displays the installed zman version and exits. `-v` with
no arguments is also a version alias; `-v [section] page` continues to open a
page in the viewer.

**`--zotman [arguments...]`** passes the request directly to zotman instead of
using zman's local viewer. Remaining arguments are passed unchanged.

In the page viewer, press `c` or F2 to open the bordered command-entry box at
the top of the page, with the cursor in the entry field. Enter a command while
scrolling; `<` and `>` indicate text outside the visible field. Press Enter to
review the parsed arguments, then choose Execute or Cancel. The preview lists
the program as argument 0; use Up/Down or Page Up/Page Down to scroll it.
Commands run only after selecting Execute and are split into arguments without
shell expansion or shell operators. Esc returns to the page.
When viewing a linked manual page, `q` or Esc returns to the referring page
with the link focused; on the initial page, they close the viewer. The viewer's
instructions are displayed on one line at the bottom of the screen.
Press F1 for a two-part tutorial covering general page viewing and command
creation. While entering a command, F1 opens the command-creation tutorial
directly.

The page list supports type-to-filter, `/` to find, Ctrl+N/Ctrl+P to move
between matches, and F1 for an interactive tutorial. The interface uses
terminal colors when available and falls back to monochrome attributes.

Page lookup searches the installed prefix's man directories and any paths in
`MANPATH`. It also checks `/usr/share/man`,
`/usr/local/share/man`, `/usr/man`, and `/usr/local/man`. Plain, gzip, bzip2,
and xz-compressed pages are supported when the corresponding Python
standard-library codec is available. If a page is not found in those
locations, zman asks a separate `man` command for its local path and still
renders the page in zman's viewer. If no usable local path is available, zman
asks zotman for formatted page output and shows it in the same viewer.

Pages that cannot be found by either source, unsupported local roff constructs,
and page read/decompression errors are reported by zman. Use
`zman --zotman <request>` to delegate a page request directly. For page
listings, zman still tries `zotman -k` if the separate `man -k` command is
unavailable or unusable. If `zotman` is not installed, delegation reports an
error and exits with status 127.

For a page name, installed/manual-page directories take precedence over a
same-named executable or working-file name. An explicit path is resolved
directly. Paths may be plain, gzip, bzip2, or xz-compressed pages. The
selection and viewer also support page links with explicit `name(section)`
references.

The page viewer supports pager-style scrolling, a linked table of contents
after the NAME section that starts collapsed, navigation history, incremental
in-page search, and clickable links to manual pages, URLs, email addresses,
and existing local paths. Use Tab and Shift+Tab to focus links. With a link
focused, arrow keys move through links and scroll the selected link into view;
press Enter to open it. Mouse clicks also open links when supported by the
terminal. Searching for a manual-page reference focuses its link so Enter opens
it and arrow keys move to neighboring links. Use `--notoc` or `-ntc` to
suppress the linked table of contents.
Tab and Shift+Tab focus the contents toggle; press Enter to expand or collapse
it. Expanding the contents focuses its title, and the arrow keys move through
entries; press Enter to open the selected section. After jumping to a section,
its heading is focused so arrows or Tab can move to links in that section.
Section headings link back to the contents. Press `h` in the viewer for its key
reference, or `t` to choose a section.

The interactive page viewer, page-selection screen, and command-entry screen
require Python with the standard-library `curses` module. `--plain` and the
automatic line-mode fallback do not require curses.

The command entry area is an argument builder, not a shell. Commands are split
with Python `shlex`, so quoted argument groups are preserved. Shell expansion,
operators, pipes, redirection, and environment expansion are not performed.
Only the command selected as Execute is run. zman then exits, with the command's
status, so the command's output stays visible.

Page text is treated as untrusted. The viewer opens only manual-page, `http`,
`https`, and `mailto` links; a local-path link is shown in the status line but
is never handed to a desktop handler.

## Environment

- `MANPATH`: additional manual-page roots (see above).
- `MANWIDTH`: wrap width for rendered pages; when unset or invalid the terminal
  width is used.
- `ZMAN_PYTHON`: Python interpreter used by the installed launcher (default
  `python3`).

Helper commands (a separate `man`, and `zotman`) are abandoned after 60
seconds and their output is decoded with replacement, so a hung or
mis-encoded helper cannot freeze or crash zman.

## Exit status

- `0`: successful completion, or cancelled interactive selection/viewing.
- `1`: manual page or keyword lookup failed, the page could not be rendered,
  or no matches were found.
- `2`: invalid command-line usage or an unknown option.
- `127`: a required external command such as `zotman` was unavailable.

## Development

Run the test suite without installing the project:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

Lint and type-check (the same checks run in CI):

```sh
python3 -m pip install ruff mypy
ruff check src tests install.py
mypy
```

The version is defined once, in `src/zman/__init__.py`; `pyproject.toml` reads
it from there. Update the `.TH` line in `man/zman.1` to match (a test checks
this). Source layout:

- `zmanp.py`: command line, page lookup, and helper commands.
- `renderer.py`: roff and plain-text rendering.
- `selection.py`: the page list.
- `page_model.py`: page document model (links, sections, emphasis).
- `viewer_draw.py`: curses drawing.
- `command_viewer.py`: the interactive viewer loop and command entry.

The project's `pyproject.toml` also supports package builds for environments
that use pip, but pip is not required to install or run the program. See
[CHANGELOG.md](CHANGELOG.md) for release notes.
