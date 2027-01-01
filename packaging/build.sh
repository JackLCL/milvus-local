#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")"/.. && pwd -P)
cd "$root"
py=$root/.cache/testsdk/venv/bin/python
export C2_MUSL=$root/.cache/musl/usr PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
unset XZ_OPT XZ_DEFAULTS PYTHONOPTIMIZE
"$py" -B packaging/bundle.py
tmp=$(mktemp -d "$root/.cache/encode.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
cp -R packaging/src "$tmp/src"
cd "$tmp"
gcc -Wall -Wextra -Werror -O3 -fPIC -shared src/fields.c -o fields.so
gcc -O3 -fPIC -shared -DC2_ENCODER src/go_pct.c -o pct.so
gcc -O3 -fPIC -shared src/cli_match.c -o cli_match.so
gcc -O2 src/adapt.c -llzma -o adapt
gcc -O2 src/solid.c -llzma -o solid
gcc -Wall -Wextra -Werror -O3 -fPIC -shared src/encode.c -o encode.so
export C2_XZ_CACHE=$root/.cache/streams
mkdir -p "$C2_XZ_CACHE"
"$py" -B "$root/packaging/pack.py" "$root/out/milvus" "$PWD"
./milvus.run "$tmp/verify"
./milvus-amd64.run "$tmp/verify"
cmp "$tmp/verify" "$root/out/milvus"
mv -f milvus.run milvus-amd64.run release.json "$root/out/"
cd "$root/out"
sha256sum milvus.run milvus milvus-amd64.run >SHA256SUMS
