#!/bin/bash
# The normal host runtime, temporary HOME and a dedicated loopback port.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
build=$(realpath "$1")
test -x "$build/milvus"
run=$(mktemp -d "$build/.smoke-XXXXXXXX")
trap 'rm -r --one-file-system -- "$run"' EXIT
mkdir "$run/home" "$run/tmp"
cd "$run/home"
env -i HOME="$PWD" PATH=/usr/bin:/bin TMPDIR="$run/tmp" GOMAXPROCS=2 OPENBLAS_NUM_THREADS=1 \
  /usr/bin/python3 -IBS "$here/smoke.py" "$build/milvus"
