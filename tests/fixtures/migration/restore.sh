#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
root=$(realpath "$here"/../../..)
wd=$(realpath "$1");shift
[[ $(dirname "$wd") == "$here" && $(basename "$wd") == run-* && -e "$wd/events.jsonl" ]]
cd "$wd"
exec env -i HOME="$wd" TMPDIR="$wd" LANG=C.UTF-8 PATH=/usr/local/bin:/usr/bin:/bin OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2 NO_PROXY='*' no_proxy='*' "$root/.cache/testsdk/venv/bin/python" -Bu "$here/destination.py" "$@"
