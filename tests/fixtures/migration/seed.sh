#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
root=$(realpath "$here"/../../..)
exe=$(realpath "$1")
wd=$(realpath "$2")
[[ $(dirname "$wd") == "$here" && $(basename "$wd") == run-* && ! -e "$wd/local" ]]
cd "$wd"
exec env -i HOME="$wd" TMPDIR="$wd" LANG=C.UTF-8 PATH=/usr/bin:/bin OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2 NO_PROXY='*' no_proxy='*' timeout -k 30 1000 unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up; exec "$@"' _ "$root/.cache/testsdk/venv/bin/python" -Bu "$here/source.py" "$exe"
