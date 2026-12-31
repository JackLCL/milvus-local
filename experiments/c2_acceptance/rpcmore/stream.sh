#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
out=$(realpath -m "${1:?output directory required}")
mkdir -p "$out"
for file in local.json compose.json summary.json;do test ! -e "$out/$file";done
cd "$A"
export TMPDIR="$out"
unshare -Urnpf --kill-child --mount-proc bash -ec 'ip link set lo up;exec "$@"' _ "$V" -Bu -m rpcmore.stream local "$out" >"$out/local.log" 2>&1 & a=$!
"$V" -Bu -m rpcmore.stream compose "$out" >"$out/compose.log" 2>&1 & b=$!
s=0
wait "$a" || s=1
wait "$b" || s=1
test "$s" == 0 || { echo "stream fixture failure $out"; exit 2; }
"$V" -B -m rpcmore.stream compare "$out"
