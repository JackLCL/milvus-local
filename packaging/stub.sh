#!/usr/bin/env bash
set -euo pipefail
umask 077
direct=()
if [[ ${3:-} == --direct ]]; then
    direct=(-DMILVUS_DIRECT_RUN -I"$(cd "$(dirname "$0")" && pwd -P)")
    set -- "$1" "$2"
fi
if [[ $# != 2 ]]; then echo "usage: $0 SRC NEW-DIRECTORY [--direct]" >&2; exit 2; fi
src=$(realpath "$1")
out=$(realpath -m -s "$2")
mkdir -- "$out"
tmp=$(mktemp -d -- "$out/.build-XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
export TMPDIR="$tmp"
unset XZ_OPT XZ_DEFAULTS PYTHONOPTIMIZE
cd "$tmp"
musl=$C2_MUSL
lib=$musl/lib/x86_64-linux-musl
sys=/usr/lib/x86_64-linux-gnu
cc=(gcc -fno-asynchronous-unwind-tables -fno-unwind-tables -fno-ident -std=gnu11 -Os
    -fstack-protector-strong -ffunction-sections -fdata-sections -Wall -Wextra -Werror
    -nostdinc -isystem "$musl/include/x86_64-linux-musl" -isystem "$musl/include"
    -isystem "$(gcc -print-file-name=include)" -idirafter /usr/include/x86_64-linux-gnu
    -idirafter /usr/include)
ld=(gcc "-Wl,-T,$src/compact.ld" -no-pie -nostdlib -static -Wl,--gc-sections
    -Wl,-z,noexecstack -Wl,-z,relro -Wl,-z,now -Wl,--build-id=none -s "$lib/crt1.o" "$lib/crti.o")
ar x "$sys/libcrypto.a" sha256.o sha256-x86_64.o x86_64cpuid.o
libraries=("$sys/liblzma.a" sha256.o sha256-x86_64.o x86_64cpuid.o "$lib/libc.a" -lgcc "$lib/crtn.o")
offset=0
for i in 1 2 3; do
    "${cc[@]}" "${direct[@]}" -DPAYLOAD_OFFSET="$offset" -c "$src/self.c" -o self.o
    "${ld[@]}" self.o "${libraries[@]}" -o stub
    length=$(stat -c%s stub)
    if [[ "$offset" == "$length" ]]; then break; fi
    offset=$length
done
[[ $i != 3 ]] || { echo "installer offset did not stabilize" >&2; exit 1; }
if readelf -lW stub | grep -E 'INTERP|RWE[[:space:]]|DYNAMIC'; then exit 1; fi
mv stub "$out/"
sha256sum "$out/stub"
