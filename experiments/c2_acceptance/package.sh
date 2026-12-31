#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
o=$(realpath -m "$1")
mkdir -p "$o"
cd "$A"
unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$V" -B package_check.py "$o"
