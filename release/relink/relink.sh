#!/usr/bin/env bash
# Use the original installation only as input, never as the output directory.
set -euo pipefail
umask 077
if [[ $# != 5 && $# != 6 ]]; then
    echo 'usage: bash relink.sh INPUTS MILVUS MODEL COMPILER NEW_OUTPUT [REPLACEMENT_LIBS]' >&2
    exit 2
fi
here=$(cd -P -- "$(dirname -- "$0")" && pwd)
inputs=$(realpath -e "$1")
python3 -IBS "$here/provide-deps.py" "$inputs" "$2" "$3"
mode=orig
if [[ $# == 6 ]]; then
    mode=changed
    [[ ! -L $inputs/changed ]]
    mkdir -p "$inputs/changed"
    for name in libgeos.a libgeos_c.a libiconv.a; do
        [[ -s $6/$name && ! -L $inputs/changed/$name ]]
        cp --remove-destination -- "$6/$name" "$inputs/changed/$name"
    done
fi
bash "$here/link.sh" "$inputs" "$4" "$5" "$mode"
python3 -IBS "$here/make-bundle.py" "$2" "$5"
