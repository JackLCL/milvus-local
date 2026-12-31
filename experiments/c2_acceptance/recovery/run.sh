#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
umask 077
ulimit -c 0
out=$(realpath -m -- "${1:?need empty result directory}")
mkdir -p -- "$out"
[[ -z $(find "$out" -mindepth 1 -maxdepth 1 -print -quit) ]] || { echo "Directory must be empty" >&2; exit 2; }
cd "$(dirname "$0")"
base=$(realpath ../../..)
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NO_PROXY='*' no_proxy='*'
unset PYTHONOPTIMIZE
exec unshare -Urnpf --kill-child --mount-proc bash -ec 'ip link set lo up;exec "$@"' _ "$base/.cache/testsdk/venv/bin/python" -Bu recovery.py "$out"
