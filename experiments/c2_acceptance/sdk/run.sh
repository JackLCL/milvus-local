#!/usr/bin/env bash
# Launch a private C2 namespace and a separate temporary default-MQ Compose project.
source "$(dirname "$0")/../env.sh"
if (( $# > 1 )); then echo "usage: $0 [empty-output-directory]" >&2;exit 2;fi
if (( $# ));then out=$(realpath -m -- "$1");fi
cd "$(dirname "$0")"
umask 077
ulimit -c 0
here=$PWD
base=$(realpath ../../..)
cache=$base/.cache/testsdk
root=$base/.cache/accept/sdk
if (( $# ));then
    mkdir -p -- "$out"
    [[ -z $(find "$out" -mindepth 1 -maxdepth 1 -print -quit) ]] || { echo "Refusing to overwrite files in $out" >&2; exit 2; }
else
    mkdir -p "$root"
    out=$(mktemp -d "$root/pair-XXXXXXXX")
fi
mkdir "$out/.running"
cleanup() {
    for artifact in "$out/gopair" "$out/Pair.class"; do
        if [[ -f "$artifact" ]]; then unlink "$artifact"; fi
    done
    rmdir "$out/.running"
}
trap cleanup EXIT
echo "SDK_RESULT=$out/result.json"
export TMPDIR="$out" OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 NODE_PATH="$cache/node_modules" NO_PROXY='*' no_proxy='*'
unset PYTHONOPTIMIZE
py=$cache/venv/bin/python
(cd "$base/tests/sdk/gosdk"; GOWORK=off GOPROXY=off go build -mod=readonly -buildvcs=false -p 3 -o "$out/gopair" "$here/pair.go")
javac -encoding UTF-8 -cp "$(cat "$cache/classpath")" -d "$out" Pair.java
unshare -Urnpf --kill-child --mount-proc bash -c 'ip link set lo up;exec "$@"' _ "$py" -Bu driver.py local "$out" >"$out/local.log" 2>&1 &
a=$!
"$py" -Bu driver.py compose "$out" >"$out/compose.log" 2>&1 &
b=$!
rc=0
wait "$a" || rc=1
wait "$b" || rc=1
if [[ $rc != 0 ]];then echo "Service fixture failed. See $out/{local,compose}.log" >&2;exit 1;fi
"$py" -Bu driver.py compare "$out"
