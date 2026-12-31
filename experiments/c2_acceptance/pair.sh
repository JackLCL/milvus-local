#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
case "$1" in surface|rest) ;; *) exit 2 ;; esac
o=$(realpath -m "$2")
mkdir -p "$o"
cd "$A"
test ! -e "$o/local.jsonl" && test ! -e "$o/compose.jsonl"
unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$V" -Bu pair.py "$1" local "$o" >"$o/local.log" 2>&1 & a=$!
"$V" -Bu pair.py "$1" compose "$o" >"$o/compose.log" 2>&1 & b=$!
s=0
wait "$a" || s=1
wait "$b" || s=1
test "$s" == 0 || { echo "fixture failure: $o"; exit 2; }
"$V" -B compare.py "$o" "$1"
