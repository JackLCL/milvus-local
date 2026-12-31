#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
umask 077
ulimit -c 0
root="$(realpath "$(dirname "$0")"/../../..)"
out=$(realpath -m "${1:-$root/.cache/accept/auth}")
mkdir -p "$out"
run=$(mktemp -d "$out/run-XXXXXXXX")
cd "$(dirname "$0")"
py="$root/.cache/testsdk/venv/bin/python"
export TMPDIR="$run" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NO_PROXY='*' no_proxy='*' PYTHONDONTWRITEBYTECODE=1
echo "$run"
unshare -Urnpf --kill-child --mount-proc bash -ec 'ip link set lo up;exec "$@"' _ "$py" -Bu pair.py local "$run" >"$run/local.log" 2>&1 &
lp=$!
"$py" -Bu pair.py compose "$run" >"$run/compose.log" 2>&1 &
rp=$!
rc=0
wait "$lp" || rc=1
wait "$rp" || rc=1
if ((rc)); then echo "Fixture failed, inspect $run" >&2; exit 1; fi
"$py" -Bu pair.py compare "$run"
