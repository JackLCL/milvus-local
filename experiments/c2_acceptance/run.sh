#!/usr/bin/env bash
# Local-only acceptance. The full profile also uses temporary loopback filesystems.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
umask 077
unset PYTHONOPTIMIZE
if [[ ${1:-} == --report && $# == 2 ]]; then
  exec python3 -B "$here/evaluate.py" "$2"
fi
export C2_PROFILE=core
case "${1:-}" in
  --full) C2_PROFILE=full; shift ;;
  --core) shift ;;
esac
if (( $# > 1 )) || [[ ${1:-} == -* ]]; then
  echo "Usage: $0 [--core | --full] [new-directory] | --report existing-directory" >&2
  exit 2
fi
source "$here/env.sh"
out=$(realpath -m "${1:-$L/.cache/accept/$C2_PROFILE-$(date +%Y%m%d-%H%M%S)-$$}")
mkdir -p "$(dirname "$out")"
mkdir "$out" || { echo "Use a new output directory" >&2;exit 2; }
echo "$out"
cd "$A"
unset FEATURES_GROUPS
"$V" -BS stage_assets.py identity "$out"
# The SDK Go module may resolve a different protocol. Verify against the
# exact server descriptor and upstream go.sum, even on fresh checkouts.
proto=github.com/milvus-io/milvus-proto/go-api/v3
if [[ ! -f "$(go env GOMODCACHE)/$proto@v3.0.8/milvuspb/milvus.pb.go" ]]; then
    (cd "$C"; GOWORK=off go mod download "$proto@v3.0.8")
fi
# Collect all groups even after a mismatch. The offline evaluator also checks the raw evidence.
stage() {
  local group=$1 rc=0
  shift
  echo "Running $group"
  bash "$@" "$out/$group" >"$out/$group.log" 2>&1 || rc=$?
  printf '%s %d\n' "$group" "$rc" >>"$out/stages.txt"
  if ((rc));then tail -4 "$out/$group.log" >&2;fi
}
# Each suite isolates its namespace, HOME and Compose project.
stage package package.sh
bash "$L/experiments/c2_install/test.sh" "$(dirname "$C2_RUN")" "$out/installation" >"$out/installation.log" 2>&1 || { tail -5 "$out/installation.log" >&2;exit 2; }
(
  stage guards guards.sh
) & a=$!
(
  stage features features/run.sh
  stage stream rpcmore/stream.sh
) & b=$!
(
  stage surface pair.sh surface
  stage rest pair.sh rest
  stage sdk sdk/run.sh
  stage admin admin/run.sh
  stage storage_v3 storage_v3.sh
) & c=$!
(
  for g in auth rpcexternal rpcmore replica export recovery;do stage "$g" "$g/run.sh";done
  stage lingua lingua.sh
) & d=$!
for pid in "$a" "$b" "$c" "$d";do wait "$pid"; done
# Detect asynchronous rebuilds, truncation or source changes during testing.
"$V" -BS - "$out" <<'CHECK'
import json,sys
from pathlib import Path
from stage_assets import inputs,sources
saved = json.loads((Path(sys.argv[1]) / 'identity.json').read_text())
assert saved == dict(inputs(), profile=saved['profile'], sources=sources())
CHECK
exec "$V" -B evaluate.py "$out"
