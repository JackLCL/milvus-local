#!/usr/bin/env bash
set -euo pipefail
umask 077
ulimit -c 0
unset PYTHONOPTIMIZE PYTHONPATH
A=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
L=$(realpath "$A/../..")
V=$L/.cache/testsdk/venv/bin/python
C=$L/.cache/engine-v2/core
export A L V C
export NO_PROXY='*' no_proxy='*' OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export C2_BINARY=$L/out/milvus C2_RUN=$L/out/milvus.run
export C2_COMPOSE=sha256:ac984671b9c46e84b401971706fea9dd5b14876faffe5606fb7d1bc6a472cb98
[[ -z "${DOCKER_HOST:-}" && $(docker context inspect --format '{{.Endpoints.docker.Host}}') == unix:///var/run/docker.sock ]]
test "$(docker image inspect milvusdb/milvus:v3.0.8 --format '{{.Id}}')" = "$C2_COMPOSE"
read -r C2_SHA C2_PACKAGE < <("$V" -BS "$A/stage_assets.py" pins)
export C2_SHA C2_PACKAGE
