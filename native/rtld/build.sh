#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-2.1-or-later
# Build only the standalone private loader. Never install it on the host.
set -euo pipefail
umask 077
export LC_ALL=C
root=$(cd "$(dirname "$0")" && pwd -P)
mode=release
if [[ ${1:-} == --custom ]]; then mode=custom; shift; fi
[[ $# == 1 ]] || { echo 'usage: build.sh [--custom] NEW_OUTPUT_DIRECTORY' >&2; exit 2; }
[[ "$(uname -sm)" == 'Linux x86_64' && "$(getconf PAGESIZE)" == 4096 ]] || exit 1
mkdir -- "$1"
out=$(cd "$1" && pwd -P)
tmp=$(mktemp -d "$out/.build.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
export TMPDIR=$tmp
dsc=glibc_2.35-0ubuntu3.19.dsc
inputs=${RTLD_SOURCES:-"$root/sources"}
if [[ ! -d "$inputs" ]]; then
  bash "$root/fetch.sh" "$tmp/sources"
  inputs="$tmp/sources"
fi
inputs=$(cd "$inputs" && pwd -P)
(cd "$inputs"; sed -n 's|  sources/|  |p' "$root/SOURCES.sha256" | sha256sum -c -)
(cd "$root"
 if [[ $mode == release ]]; then
   grep -v '  sources/' SOURCES.sha256 | sha256sum -c -
 else
   echo 'Custom build. Modified local inputs are allowed.' >&2
 fi
 sha256sum dl-local.h rtld.patch >"$out/patches.sha256"
)
tools=${RTLD_TOOLS:-}
if [[ -n "$tools" ]]; then
  tools=$(cd "$tools" && pwd -P)
  (cd "$tools"; sha256sum -c "$root/TOOLS.sha256")
  for name in bison gawk; do dpkg-deb -x "$tools/$name.deb" "$tmp/tools"; done
  export BISON_PKGDATADIR="$tmp/tools/usr/share/bison" PATH="$tmp/tools/usr/bin:/usr/bin:/bin"
fi
for name in gcc g++ make strip gawk bison m4 perl dpkg-source patch; do
  command -v "$name" >/dev/null || { echo "Missing tool $name" >&2; exit 1; }
done
# Exact source files were pinned and verified above. This flag disables only
# the dpkg-source signature check, which may lack the uploader's key.
(cd "$inputs"; dpkg-source --no-check -x "$dsc" "$tmp/glibc") >"$out/extract.log" 2>&1
patch --batch --fuzz=0 -d "$tmp/glibc" -p1 < "$root/rtld.patch"
cp "$root/dl-local.h" "$tmp/glibc/elf/"
mkdir "$tmp/build"
(
  cd "$tmp/build"
  ../glibc/configure --prefix=/usr --disable-werror --enable-multi-arch \
    --enable-static-pie --enable-cet --enable-stack-protector=strong \
    --enable-bind-now --enable-kernel=3.2 --with-pkgversion='Milvus Local 2.35-0ubuntu3.19' \
    CFLAGS='-O3 -fno-omit-frame-pointer'
  make -j"${JOBS:-6}" lib
) >"$out/compile.log" 2>&1 || { tail -15 "$out/compile.log" >&2; exit 1; }
strip --strip-unneeded -o "$out/milvus-rtld" "$tmp/build/elf/ld.so"
cd "$out"
sha256sum milvus-rtld >loader.sha256
cat loader.sha256
if [[ $mode == release ]]; then sha256sum -c "$root/LOADER.sha256"; fi
./milvus-rtld --version
