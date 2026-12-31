#!/usr/bin/env bash
# Paired, private, disposable C2 and upstream Standalone fixtures.
source "$(dirname "$0")/../env.sh"
destination=$(realpath -m "${1:-.}")
cd "$(dirname "$0")"
umask 077
ulimit -c 0
root="$(realpath ../../..)"
py="$root/.cache/testsdk/venv/bin/python"
base="$root/.cache/accept/admin"
if [[ $# -gt 0 ]]; then base=$destination; fi
mkdir -p "$base"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 NO_PROXY='*' no_proxy='*' PYTHONDONTWRITEBYTECODE=1
run=$(mktemp -d "$base/run-XXXXXXXX")
echo "$run"
export TMPDIR="$run"
ADMIN_ISOLATED=yes unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$py" -Bu check.py local "$run" >"$run/local.log" 2>&1 &
local_pid=$!
"$py" -Bu check.py compose "$run" >"$run/compose.log" 2>&1 &
compose_pid=$!
rc=0
wait "$local_pid" || rc=1
wait "$compose_pid" || rc=1
if (( rc )); then
    echo "Fixture failed. See private logs at $run" >&2
    exit 1
fi
"$py" -Bu check.py compare "$run"
