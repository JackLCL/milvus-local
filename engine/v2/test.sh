#!/usr/bin/env bash
# Run against the same private, patched module graph used to build Local v2.
set -euo pipefail
cd "$(dirname "$0")"/../..
root=$(pwd -P)
cache=$root/.cache/engine-v2
runtime=$(realpath "${STOCK_ROOT:-.cache/lean/new/.milvus/current}")
if [[ ${1:-} == --stage ]]; then
    NATIVE_LIB_DIR=$runtime/lib COMPACT=1 ARCH=amd64 LOCAL_COMPACT_V2=1 bash engine/build.sh --stage-for-tests
fi
cmp engine/v2/insert.go.in "$cache/core/internal/proxy/channelmgr/local_insert.go"
cmp engine/v2/insert_test.go.in "$cache/core/internal/proxy/channelmgr/local_insert_test.go"
cmp engine/v2/column_test.go.in "$cache/core/internal/storage/local_column_test.go"
cmp engine/v2/dense.go.in "$cache/core/internal/storage/local_dense.go"
cmp engine/v2/dense_test.go.in "$cache/core/internal/storage/local_dense_test.go"
cmp engine/v2/handoff.go.in "$cache/core/internal/localhandoff/local_handoff.go"
cmp engine/v2/handoff_test.go.in "$cache/core/internal/localhandoff/local_handoff_test.go"
cmp engine/v2/closing_test.go.in "$cache/core/internal/streamingnode/server/local_closing_test.go"
cmp engine/v2/load.go.in "$cache/core/internal/querycoordv2/meta/local_load.go"
cmp engine/v2/load_test.go.in "$cache/core/internal/querycoordv2/meta/local_load_test.go"
cmp engine/v2/presence.go.in "$cache/core/pkg/config/local_presence.go"
cmp engine/v2/presence_test.go.in "$cache/core/pkg/config/local_presence_test.go"
cmp engine/v2/request.go.in "$cache/core/internal/distributed/proxy/httpserver/local_request.go"
cmp engine/v2/request_test.go.in "$cache/core/internal/distributed/proxy/httpserver/local_request_test.go"
cmp engine/v2/block_test.go.in "$cache/core/.woodpecker/server/storage/objectstorage/local_block_test.go"
cmp engine/v2/channels_test.go.in "$cache/core/internal/streamingnode/server/walmanager/local_channels_test.go"
cmp engine/v2/target.go.in "$cache/core/pkg/util/retry/local_target.go"
cmp engine/v2/target_test.go.in "$cache/core/pkg/util/retry/local_target_test.go"
cmp engine/v2/physical.go.in "$cache/core/pkg/util/hardware/local_physical.go"
cmp engine/v2/physical_test.go.in "$cache/core/pkg/util/hardware/local_physical_test.go"
cmp engine/v2/defaults_test.go.in "$cache/core/pkg/util/paramtable/local_defaults_test.go"
cmp engine/v2/ingress.go.in "$cache/core/internal/localdrain/local_ingress.go"
cmp engine/v2/ingress_test.go.in "$cache/core/internal/localdrain/local_ingress_test.go"
cmp engine/v2/metadata.go.in "$cache/core/internal/localwal/local_metadata.go"
cmp engine/v2/metadata_test.go.in "$cache/core/internal/localwal/local_metadata_test.go"
cmp engine/v2/drain_test.go.in "$cache/core/internal/streamingcoord/client/assignment/local_drain_test.go"
cmp engine/v2/pool_test.go.in "$cache/core/.ants/local_pool_test.go"
cmp engine/v2/ready_test.go.in "$cache/core/internal/streamingnode/server/wal/interceptors/local_ready_test.go"
[[ ! -L "$cache" && -d "$cache/core/.ants" && -f "$cache/core/pkg/config/local_yaml_test.go" ]]
exec 8>"$cache/build.lock"
flock 8
cd "$cache/core"
export GOWORK=off GOFLAGS='' GOTOOLCHAIN=go1.26.12 GOTELEMETRY=off CGO_ENABLED=1
export GOTMPDIR="$cache" GOMAXPROCS="${JOBS:-3}"
test_go() {
    go test -race -mod=readonly -tags dynamic,test -gcflags='all=-N -l' \
        -timeout=300s -count=1 "$@"
}

# Never direct configuration mutation tests at an existing etcd instance.
tmp=$(mktemp -d "$cache/race.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
id=$(docker create --network none quay.io/coreos/etcd:v3.5.25)
trap 'docker rm -fv "$id" >/dev/null; rm -rf -- "$tmp"' EXIT
docker cp "$id:/usr/local/bin/etcd" "$tmp/etcd"

wp=github.com/zilliztech/woodpecker
pkg=github.com/milvus-io/milvus/pkg/v3
test_go -count=20 github.com/milvus-io/milvus/cmd/local/storage/loopidle
test_go -count=10 -run "^TestLocalTarget" "$pkg/util/retry"
test_go "$pkg/util/retry"
test_go -count=10 ./internal/localhandoff
test_go -count=10 ./internal/localdrain
test_go -count=2 ./internal/localwal
test_go go.etcd.io/etcd/server/v3/wal
test_go -count=10 -run '^TestLocal' "$wp/server/storage/objectstorage"
test_go "$wp/server/storage/objectstorage" "$wp/server/storage/codec" "$pkg/util/hardware"
test_go -c -o "$tmp/config.test" "$pkg/config"
bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --unshare-net --unshare-pid \
    --setenv TMPDIR /tmp --setenv GOTMPDIR /tmp --chdir "$PWD/pkg/config" -- bash -eu -c '
    "$1/etcd" --data-dir /tmp/config-etcd --log-level error &
    pid=$!
    trap "kill $pid; wait $pid || true" EXIT
    ETCD_ENDPOINTS=127.0.0.1:2379 "$1/config.test" -test.timeout 300s
' _ "$tmp"
test_go -run '^Test(SegmentAppender|ReplicaAppender|SequentialExecutor)' "$wp/woodpecker/segment"
test_go -count=5 -run '^TestLocalPoolCycles$' github.com/panjf2000/ants/v2
test_go -run '^Test(Purge|WithDisablePurge|Reboot|Release|DefaultPoolRelease)' github.com/panjf2000/ants/v2

# Exercise the actual WAL interceptor chain and append/retry/fencing paths.
# All etcd, temporary files and listeners live in a fresh namespace per suite.
export PKG_CONFIG_PATH=$cache/pc LIBRARY_PATH=$runtime/lib
export CGO_LDFLAGS="-Wl,--allow-shlib-undefined"
ulimit -c 0
for suite in interceptors adaptor assignment balancer packing column server meta dist paramtable httpserver walmanager; do
    opts=()
    case "$suite" in
        assignment) package=./internal/streamingcoord/client/assignment ;;
        balancer) package=./internal/streamingcoord/server/balancer ;;
        packing) package=./internal/proxy/channelmgr ;;
        server|meta|dist|paramtable)
            case "$suite" in
                server) package=./internal/streamingnode/server ;;
                paramtable) package=$pkg/util/paramtable ;;
                *) package="./internal/querycoordv2/$suite" ;;
            esac
            opts+=('-test.run=^Test(Local|Knowhere|DispatchLoop|DistHandler)')
            ;;
        walmanager) package=./internal/streamingnode/server/walmanager ;;
        httpserver)
            package=./internal/distributed/proxy/httpserver
            opts+=('-test.run=^Test(Local|BindCollectionDataMetadata)')
            ;;
        column)
            package=./internal/storage
            opts+=('-test.run=^Test(Local|SerDe|CalculateArraySize|ArrayOfVector|DeserializeArrayOfVector|ElementNullableArrayOfVector|DeserializeElementNullableArrayOfVector|ActualSizeInBytes|BuildRecord|Sort|MergeSort|RadixSort)')
            ;;
        *) package="./internal/streamingnode/server/wal/$suite" ;;
    esac
    test_go -c -o "$tmp/$suite.test" "$package"
    bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --tmpfs /var \
        --unshare-net --unshare-pid --chdir /tmp -- \
        env -i PATH=/usr/bin:/bin HOME=/tmp TMPDIR=/tmp GOTMPDIR=/tmp MILVUSCONF="$PWD/configs" \
        GOMAXPROCS="$GOMAXPROCS" OPENBLAS_NUM_THREADS=1 LOCALSTORAGE_PATH=/tmp/milvus-data \
        ETCD_ENDPOINTS=127.0.0.1:2379 bash -eu -c '
            "$1/etcd" --data-dir /tmp/etcd --log-level error &
            pid=$!
            trap "kill $pid; wait $pid || true" EXIT
            shift
            "$@"
        ' _ "$tmp" "$runtime/runtime/ld-linux-x86-64.so.2" --library-path "$runtime/lib:$runtime/runtime" \
            "$tmp/$suite.test" -test.v -test.timeout=300s "${opts[@]}"
done
