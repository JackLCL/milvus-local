#!/usr/bin/env bash
# Only runs in the private C2 acceptance workspace. No product changes.
source "$(dirname "$0")/../env.sh"
umask 077
ulimit -c 0
unset PYTHONOPTIMIZE
here=$(cd "$(dirname "$0")" && pwd)
local_root=$(realpath "$here/../../..")
output=${1:-"$local_root/.cache/accept/features/$(date +%Y%m%dT%H%M%S)-$$"}
mkdir -p "$output"
output=$(realpath "$output")
cd "$here"
py="$local_root/.cache/testsdk/venv/bin/python"
export NO_PROXY='*' no_proxy='*' OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
read -ra groups <<< "${FEATURES_GROUPS:-core extra advanced}"
for module in "${groups[@]}"; do
 [[ "$module" =~ ^(core|extra|advanced)$ && ! -e "$output/$module.local.jsonl" && ! -e "$output/$module.compose.jsonl" ]]
 run() {
   local candidate=$1
   shift
   "$@" "$py" -Bu probe.py "$module" "$candidate" "$output" > "$output/$module.$candidate.log" 2>&1
 }
 if [[ $module == extra ]]; then
   run local timeout -k 20s 850s unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ &
 else
   run local timeout -k 20s 850s bash network.sh &
 fi
 left=$!
 run compose timeout -k 50s 850s &
 right=$!
 rc=0
 wait "$left" || rc=1
 wait "$right" || rc=1
 if [[ $rc -ne 0 ]];then
    echo "Test environment failed: inspect $output/$module.*.log"
    exit "$rc"
 fi
done
"$py" -B report.py "$output" "${groups[@]}"
