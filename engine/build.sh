#!/usr/bin/env bash
# Build Local's private Linux CPU engine, never in the parent Go module.
set -euo pipefail
cd "$(dirname "$0")"/..
local_root="$(pwd -P)"
src="$local_root/engine"
pin="$(cat core.lock)"
version=3.0.8
arch=amd64
cache="$local_root/.cache/engine-v2"
[[ $(uname -sm) == "Linux x86_64" && ! -L .cache && ! -L "$cache" ]]
mkdir -p "$cache"
exec 8>"$cache/build.lock"
flock 8
bash build/deps.sh
export GOWORK=off GOTOOLCHAIN=go1.26.12 GOTMPDIR="$cache" GOTELEMETRY=off
bash storage/prepare.sh
cd "$cache"
out=${ENGINE_OUTPUT:-milvus}
[[ "$out" =~ ^[[:alnum:]_-]+$ ]]
tmp="$(mktemp -d "$cache/build.XXXXXXXX")"
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/core" include/{common,rocksdb,librdkafka} pc
tar xzf "$local_root/.cache/download/$pin.tar.gz" --no-same-owner --strip-components=1 -C "$tmp/core"
# Use a fresh source tree every time. Never edit the checkout or Go module cache.
if [[ -e core ]]; then mv -T core "$tmp/previous"; fi
mv -T "$tmp/core" core
mkdir -p core/cmd/local/early
cp "$src/main.go.in" core/cmd/local/main.go
cp "$src/early.go.in" core/cmd/local/early/early.go
# Keep Milvus's effective versions for all shared modules. In particular, etcd
# requires the original bbolt and /metrics relies on Prometheus parser behavior.
(cd core && patch --batch --fuzz=0 --quiet -p0) < "$src/module.patch"
cat "$src/extra.sum" >> core/go.sum
(cd core && python3 "$src/woodpecker.py")
(cd core && python3 -B "$src/v2/prepare.py")
python3 "$src/overlay.py"

lib="$local_root/.cache/kit/lib"
for name in milvus_core milvus-storage rocksdb rdkafka jemalloc; do
    [[ -f "$lib/lib$name.so" ]] || { echo "Missing lib$name.so in $lib" >&2; exit 1; }
    cat > "pc/$name.pc" <<PC
Name: $name
Description: Milvus Local native linkage
Version: $version
Libs: -L$lib -l$name
Cflags: -I$local_root/.cache/kit/headers -I$cache/core/internal/core/src -I$cache/core/internal/storagev2/packed
PC
done

export GOOS=linux GOARCH="$arch" CGO_ENABLED=1 PKG_CONFIG_PATH="$cache/pc" LIBRARY_PATH="$lib"
export CGO_LDFLAGS="-Wl,--allow-shlib-undefined"
bash "$local_root/native/lingua/stage.sh"
prefix=github.com/milvus-io/milvus/cmd
ldflags="-s -w -X $prefix/local/early.version=$version -checklinkname=0"
ldflags+=" -X $prefix/milvus.GoVersion=go1.26.12 -X $prefix/milvus.MilvusVersion=$version"
ldflags+=" -X $prefix/milvus.BuildTags=v$version -X $prefix/milvus.GitCommit=${pin:0:8}"
ldflags+=" -funcalign=1"
(
    cd core
    go build -trimpath -overlay ../overlay.json -buildvcs=false -mod=readonly -p "${JOBS:-4}" \
        -tags dynamic,sonic,with_jemalloc,bytedance_tango -ldflags="$ldflags" \
        -gcflags='github.com/milvus-io/milvus/internal/...=-l' -o "$tmp/engine" ./cmd/local
)
strip --strip-unneeded "$tmp/engine"
python3 -B "$local_root/native/goelf/fold.py" fold "$tmp/engine" "$tmp/folded" > fold.json
mv -T "$tmp/folded" "$out"
