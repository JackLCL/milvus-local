#!/usr/bin/env bash
# Rebuild a pinned self-extracting installer from individual runtime inputs.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
parts=$(realpath -e "$1")
debs=$(realpath -e "$2")
mkdir "$3"
cd "$3"
export PYTHON=${PYTHON:-python3}
"$PYTHON" -IBS "$root/image.py" assemble "$parts" milvus
bash "$root/toolchain.sh" "$debs"
bash "$root/encode.sh" "$PWD/milvus"
bash "$root/stub.sh"
bash "$root/stub.sh" --direct
"$PYTHON" -IBS "$root/image.py" seal . install.run
sha256sum milvus install.run milvus-arm64.run
