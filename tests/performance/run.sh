#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
umask 077
ulimit -c 0
python=.cache/testsdk/venv/bin/python
if [[ ! -x "$python" ]]; then
    echo 'Run bash tests/sdk/prepare.sh python first.' >&2
    exit 1
fi
for file in milvus.run milvus manifest.json release.json; do
    if [[ ! -f "out/$file" ]]; then
        echo "Missing out/$file. Build and package Milvus Local first." >&2
        exit 1
    fi
done
export NO_PROXY='*' no_proxy='*' no_grpc_proxy='*'
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
exec "$python" -IB tests/performance/benchmark.py "$@"
