# qman-zos

A small, dependency-free Python manual-page viewer for z/OS UNIX. It is an
independent CLI implementation inspired by [Qman](https://github.com/plp13/qman),
not a port of its C source or its interactive terminal UI.

The `qman` and `man` commands render plain-text pages and a useful subset of
roff man-page macros. If a request cannot be handled locally, qman runs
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
copies the Python modules, creates executable `qman` and `man` launchers, and
installs `qman.1`. If `chtag` is available, it tags installed files as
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
for file in "$prefix/bin/qman" "$prefix/bin/man" "$prefix/share/man/man1/qman.1"; do
    chtag -tc ISO8859-1 "$file"
done
find "$prefix/lib/qman-zos/qman" -type f -name '*.py' -exec chtag -tc ISO8859-1 {} \;
```

Install the zopen `man-db` package and run `mandb` to index the installed
manual page. The page is installed under `share/man/man1`.

## Use

```sh
man printf
man 1 printf
qman ./my-command.1
./src/qman/qmanp.py --version
```

Page lookup uses `MANPATH` when set, then checks the common locations
`/usr/share/man`, `/usr/local/share/man`, `/usr/man`, and `/usr/local/man`.
Plain, gzip, bzip2, and xz-compressed pages are supported when the corresponding
Python standard-library codec is available.

Requests that are not supported locally (for example `man -k`) and pages with
unsupported roff constructs are passed through to `zotman`. If `zotman` is not
installed, qman prints an error and exits with status 127.

This initial CLI viewer does not implement Qman's interactive navigation,
search, or hyperlinks.

## Development

Run the test suite without installing the project:

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
```

The project's `pyproject.toml` also supports package builds for environments
that use pip, but pip is not required to install or run the program.
