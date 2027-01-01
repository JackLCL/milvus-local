#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
export OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
unset XZ_OPT XZ_DEFAULTS PYTHONOPTIMIZE
cp -R "$root/src" src
gcc -O3 -fPIC -shared src/fields.c -o fields.so
gcc -O3 -fPIC -shared -DC2_ENCODER src/go_pct.c -o pct.so
gcc -O3 -fPIC -shared src/cli_match.c -o cli_match.so
gcc -O2 src/adapt.c -llzma -o adapt
"${PYTHON:-python3}" -Bu "$root/pack.py" "$1" "$PWD"
