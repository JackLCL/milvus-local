#!/usr/bin/env bash
# No client endpoint or credentials are accepted. pair.py creates fresh instances.
source "$(dirname "$0")/../env.sh"
out=$(realpath -m "${1:?output directory required}")
mkdir -p "$out"
test ! -e "$out/local.jsonl"
test ! -e "$out/compose.jsonl"
test ! -e "$out/review.json"
cd "$A"
unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$V" -Bu pair.py replica.probe local "$out" >"$out/local.log" 2>&1 & a=$!
"$V" -Bu pair.py replica.probe compose "$out" >"$out/compose.log" 2>&1 & b=$!
s=0
wait "$a" || s=1
wait "$b" || s=1
test "$s" == 0 || { echo "fixture failure: $out"; exit 2; }
"$V" -B -m replica.probe "$out"
