set -euo pipefail
cd "$(dirname "$0")"
L=$(realpath ../../..)
for name in "$1" "$2"; do
 test -x "$name/milvus"
done
export MILVUS_LOCAL_LINGUA_URL=file://$L/out/compact-v2/lingua-3.0.8-amd64.bin
if [ "${OFFLINE:-0}" = 1 ]; then export MILVUS_LOCAL_LINGUA_URL=file:///nonexistent-milvus-c2; fi
export TEST_ONLY=yes
ulimit -c 0
exec timeout 1100 unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$L/.cache/testsdk/venv/bin/python" -Bu check.py "$@"
