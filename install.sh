#!/bin/sh
set -eu
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
if [ ! -f "$root/install.py" ] && [ -f "$root/ely/cli.py" ] && [ "$#" -eq 1 ]; then
    case "$1" in -*) exit 2 ;; esac
    exec "${PYTHON:-python3}" -I -B "$root/tools/install_code.py" "$root" "$1"
fi
exec "${PYTHON:-python3}" "$root/install.py" "$@"
