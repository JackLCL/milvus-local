#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
out=$(realpath -m "${1:?output directory required}")
mkdir -p "$out"
for file in local.jsonl compose.jsonl summary.json;do test ! -e "$out/$file";done
cd "$A"
export ADMIN_ISOLATED=yes TMPDIR="$out"
test "$(docker image inspect python:3.8.20-slim-bookworm --format '{{.Id}}')" = "sha256:b5f62925bd0f63f48cc8acd5e87d0c3a07e2f229cd2fb0a9586e68ed17f45ee3"
unshare -Urnpf --kill-child --mount-proc bash -ec 'ip link set lo up;exec "$@"' _ "$V" -Bu -m rpcmore.probe run local "$out" >"$out/local.log" 2>&1 & a=$!
"$V" -Bu -m rpcmore.probe run compose "$out" >"$out/compose.log" 2>&1 & b=$!
s=0
wait "$a" || s=1
wait "$b" || s=1
test "$s" == 0 || { echo "fixture failure: $out"; exit 2; }
"$V" -B -m rpcmore.probe compare "$out"
