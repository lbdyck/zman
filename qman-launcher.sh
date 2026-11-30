#!/bin/sh

bindir=$(dirname "$0")
prefix=$(CDPATH= cd "$bindir/.." && pwd) || exit 127
PYTHONPATH="$prefix/lib/qman-zos${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
exec "${QMAN_PYTHON:-python3}" -m qman.qmanp "$@"
