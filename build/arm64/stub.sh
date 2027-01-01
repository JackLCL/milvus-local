#!/usr/bin/env bash
set -euo pipefail
umask 077
src=$PWD/src
a=$PWD
sys=$PWD/target/usr
lib=$sys/lib/aarch64-linux-gnu
crt=$sys/lib/aarch64-linux-musl
musl=$sys
export PATH="$a/cross/usr/bin:$PATH"
mkdir static
cd static
ar x "$lib/libcrypto.a" libcrypto-lib-{sha256,sha256-armv8,arm64cpuid}.o
cp "$src/self.c" self.c
offset=0
for i in 1 2 3 4;do
 "$a/cc" -march=armv8-a -Os -fno-ident -fno-asynchronous-unwind-tables -fno-unwind-tables -std=gnu11 \
   -fstack-protector-strong -ffunction-sections -fdata-sections -Wall -Wextra -Werror -DOPENSSL_SUPPRESS_DEPRECATED \
   -I"$src" -nostdinc -isystem "$musl/include/aarch64-linux-musl" -isystem "$("$a/cc" -print-file-name=include)" \
   -isystem "$sys/include/aarch64-linux-gnu" -isystem "$sys/include" -DPAYLOAD_OFFSET="$offset" -c self.c -o self.o
 "$a/cc" -nostdlib -static -no-pie -Wl,--gc-sections -Wl,-z,noexecstack -Wl,-z,relro -Wl,-z,now -Wl,--build-id=none -s \
   "$crt/crt1.o" "$crt/crti.o" self.o "$lib/liblzma.a" libcrypto-*.o "$crt/libc.a" -lgcc "$crt/crtn.o" -o stub
 n=$(stat -c %s stub)
 [[ "$offset" != "$n" ]] || break
 offset=$n
done
[[ $i != 4 ]]
readelf -lW stub >header
if grep -E 'INTERP|RWE[[:space:]]|DYNAMIC' header;then exit 1;fi
stat -c %s stub
sha256sum stub
