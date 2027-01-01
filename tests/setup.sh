#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"/..
umask 077
bash tests/sdk/prepare.sh
bash tests/fixtures/migration/prepare.sh
mkdir -p out/compact-v2
model=lingua-3.0.8-amd64.bin
if [[ ! -e out/compact-v2/$model ]];then
    cp ".cache/download/$model" "out/compact-v2/$model"
fi
echo "528281446dd2eda498bde3448b7c0a6badf05551e1b8cdb23625d40733c76ef3  out/compact-v2/$model" | sha256sum -c -
for image in milvusdb/milvus:v3.0.8 quay.io/coreos/etcd:v3.5.25 milvusdb/minio:RELEASE.2024-12-18T13-15-44Z python:3.8.20-slim-bookworm; do
    docker image inspect "$image" >/dev/null 2>&1 || docker pull "$image"
done
