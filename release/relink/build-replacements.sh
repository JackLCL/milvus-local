#!/usr/bin/env bash
# Build alternative LGPL libraries for a local relink. No installation or network.
set -euo pipefail
umask 077
[[ $# == 3 ]] || { echo 'usage: bash build-replacements.sh SOURCES COMPILER NEW_DIR' >&2; exit 2; }
src=$(realpath "$1")
toolchain=$(realpath "$2")
out=$(realpath -m "$3")
jobs=${JOBS:-4}
[[ $jobs =~ ^[1-9][0-9]*$ ]]
mkdir -m700 "$out"
cd "$out"
(cd "$src" && sha256sum --strict --check --quiet - <<'SUMS'
d96db96011259178a35555a0f6d6e75a739e52a495a6b2aa5efb3d75390fbc39  geos/geos-3.12.0.tar.bz2
8f74213b56238c85a50a5329f77e06198771e70dd9a739779f4c02f65d971313  libiconv/libiconv-1.17.tar.gz
fc0491565e9221f5695d65f5b6b07ecc3401db0d33808e8e3a974a72c9921556  libiconv/patches/1.17-001-fix-error-function-declaration-without-prototype.patch
SUMS
)
cmake -E tar xf "$src/geos/geos-3.12.0.tar.bz2"
cmake -E tar xf "$src/libiconv/libiconv-1.17.tar.gz"
patch -d libiconv-1.17 -p1 < "$src/libiconv/patches/1.17-001-fix-error-function-declaration-without-prototype.patch"
# Opt-in markers give the smoke test a way to prove that both replacements made it into the result.
if [[ ${MARK_TEST_LIBRARIES:-0} == 1 ]]; then
    echo 'extern "C" __attribute__((visibility("default"))) int ML_GEOS_relink_test() { return 3120; }' >>geos-3.12.0/capi/geos_ts_c.cpp
    echo '__attribute__((visibility("default"))) int ML_ICONV_relink_test(void) { return 117; }' >> libiconv-1.17/lib/iconv.c
fi
prefix="$toolchain/bin/x86_64-conda-linux-gnu"
export CC="$prefix-gcc" CXX="$prefix-g++" AR="$prefix-ar" RANLIB="$prefix-ranlib" LC_ALL=C
export CFLAGS="-O3 -DNDEBUG -fPIC -ffile-prefix-map=$PWD=/src"
export CXXFLAGS="$CFLAGS -std=c++20"
(
  cd libiconv-1.17
  ./configure --disable-shared --enable-static --with-pic --prefix="$out/local"
  make -j"$jobs" lib/localcharset.h
  make -j"$jobs" -C lib
)
cmake -S geos-3.12.0 -B build -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_POSITION_INDEPENDENT_CODE=ON -DBUILD_SHARED_LIBS=OFF -DBUILD_TESTING=OFF \
  -DBUILD_DOCUMENTATION=OFF -DBUILD_BENCHMARKS=OFF -DBUILD_GEOSOP=OFF \
  -DBUILD_ASTYLE=OFF -DCMAKE_CXX_STANDARD=20
cmake --build build --parallel "$jobs" --target geos_c
mkdir changed
cp build/lib/libgeos{,_c}.a libiconv-1.17/lib/.libs/libiconv.a changed/
sha256sum changed/*.a
