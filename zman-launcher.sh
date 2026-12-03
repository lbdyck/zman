#!/bin/sh

bindir=$(dirname "$0")
prefix=$(CDPATH= cd "$bindir/.." && pwd) || exit 127
PYTHONPATH="$prefix/lib/zman${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
exec "${ZMAN_PYTHON:-python3}" -m zman.zmanp "$@"
