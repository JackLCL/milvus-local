#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
out=$(realpath -m "$1")
mkdir -p "$out"
cd "$A"
test ! -e "$out/local.json" && test ! -e "$out/compose.json"
unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$V" -Bu storage_v3.py local "$out" >"$out/local.log" 2>&1 & local_pid=$!
"$V" -Bu storage_v3.py compose "$out" >"$out/compose.log" 2>&1 & other=$!
rc=0
wait "$local_pid" || rc=2
wait "$other" || rc=2
(( rc == 0 )) || exit "$rc"
cmp "$out/local.json" "$out/compose.json"
