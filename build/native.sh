#!/usr/bin/env bash
# Build-time only. Never ship a Docker daemon or build tools with Local.
set -euo pipefail
umask 077
cd "$(dirname "$0")"/..
pin=$(cat core.lock)
[[ "$pin" == 5cb562accd9a7228bda1a4310f00171f3aee2547 ]]
dest=$PWD/.cache/download
mkdir -p "$dest"
tmp=$(mktemp -d "${TMPDIR:-/tmp}/milvus-inputs.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
get() {
    local name=$1 url=$2 expect=$3
    if [[ ! -f "$dest/$name" ]]; then
        curl -qfsSL --retry 3 --proto '=https' --proto-redir '=https' "$url" -o "$tmp/$name"
        echo "$expect  $tmp/$name" | sha256sum -c -
        mv "$tmp/$name" "$dest/$name"
    fi
    echo "$expect  $dest/$name" | sha256sum -c -
}
get "$pin.tar.gz" "https://codeload.github.com/milvus-io/milvus/tar.gz/$pin" \
    974601caf67d28c03fd6d554a87aa1603e760a3d0f853dffee8a448fd6be3aa2
get svs-cpp-runtime-bindings.tar.gz \
    https://github.com/intel/ScalableVectorSearch/releases/download/v0.5.1/svs-cpp-runtime-bindings.tar.gz \
    0f56683e7759ed953a8becff092228c3afa14690c427bb76dd3f80a4ac535130
mkdir "$tmp/svs"
tar xzf "$dest/svs-cpp-runtime-bindings.tar.gz" -C "$tmp/svs" --no-same-owner \
    ./lib/libsvs_runtime.so.0.5.1 ./LICENSE ./THIRD-PARTY-PROGRAMS ./share/doc/eve-2023.2.15/LICENSE.md
image=$(python3 -BS -c 'import json;print(json.load(open("build/image-inputs.json"))["image"])')
docker image inspect "$image" > /dev/null 2>&1 || docker pull --platform linux/amd64 "$image"
loader="${RTLD_BUILD:-}"
if [[ -z "$loader" ]]; then
    if [[ -z "${RTLD_TOOLS:-}" ]]; then
        bash native/rtld/fetch.sh --tools "$tmp/build-tools"
        export RTLD_TOOLS="$tmp/build-tools"
    fi
    bash native/rtld/build.sh "$tmp/loader"
    loader="$tmp/loader/milvus-rtld"
fi
echo "$(cut -d' ' -f1 native/rtld/LOADER.sha256)  $loader" | sha256sum -c -
python3 -BS build/image_kit.py --loader "$loader" --svs "$tmp/svs/lib/libsvs_runtime.so.0.5.1" \
    --model "$tmp/model" "$tmp/kit" > "$tmp/image-report.json"
python3 -BS build/public_headers.py --sources "$dest" --headers "$tmp/kit/headers"
base="$tmp/kit/base"
mkdir -p "$base"/notices/{svs,glibc}
docker run --rm --network none --read-only --entrypoint /bin/sh "$image" -ec \
    'cd /milvus && tar -cf - --exclude=configs/cert --exclude=configs/ssl --exclude=configs/pgo configs' \
    | tar -xf - --no-same-owner -C "$base"
docker run --rm --network none --read-only --entrypoint /bin/sh "$image" -ec \
    'cd /usr/share && tar -cf - common-licenses doc/*/copyright' \
    | tar -xf - --no-same-owner -C "$base/notices"
tar -xOf "$dest/$pin.tar.gz" "milvus-$pin/LICENSE" > "$base/notices/MILVUS-LICENSE"
cp native/rtld/licenses/* "$base/notices/glibc/"
cp -r "$tmp/svs"/{LICENSE,THIRD-PARTY-PROGRAMS,share} "$base/notices/svs/"
echo "Milvus Local with Milvus v3.0.8 CPU libraries. Internal evaluation build pending third-party distribution review." >"$base/notices/ABOUT"
# Use a reproducible archive. The consumer pins the full archive hash.
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 --mode='u+rwX,go+rX' \
    -C "$tmp" -cf - kit | gzip -n -1 > "$tmp/runtime.tar.gz"
echo "3e323963f9228a2b623b04233f875cd0d9671fc03dd2845cd944b7445b101b4a  $tmp/runtime.tar.gz" | sha256sum -c -
mv "$tmp/runtime.tar.gz" "$dest/native-linux-amd64-v3.0.8.tar.gz"
mv "$tmp/model" "$dest/lingua-3.0.8-amd64.bin"
