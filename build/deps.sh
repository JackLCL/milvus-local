#!/usr/bin/env bash
# Run under the engine build lock. Check every input before unpacking it.
set -euo pipefail
root="$(cd "$(dirname "$0")"/.. && pwd -P)"
cd "$root"
pin=$(cat core.lock)
[[ "$pin" == 5cb562accd9a7228bda1a4310f00171f3aee2547 ]]
cache="$root/.cache/download"
native="$cache/native-linux-amd64-v3.0.8.tar.gz"
if [[ ! -f "$native" ]]; then bash build/native.sh; fi
# The image profile uses the official CPU image. A custom rebuild must opt in
# and supply an independently verified digest. Never derive trust from the file.
expected=2faf2befc0f6e26c05a0d87ffb427b970959411dda2e294888b4bc4a8b266982
# The first cache has identical libraries and an older project description.
previous=3e323963f9228a2b623b04233f875cd0d9671fc03dd2845cd944b7445b101b4a
if [[ -n "${MILVUS_LOCAL_NATIVE_SHA256:-}" ]]; then
    [[ "$MILVUS_LOCAL_NATIVE_SHA256" =~ ^[0-9a-f]{64}$ ]] || exit 2
    expected=$MILVUS_LOCAL_NATIVE_SHA256
elif echo "$previous  $native" | sha256sum -c --status; then
    expected=$previous
fi
printf '%s  %s\n' "$expected" "$native" \
    6281158a1c0ea3c3e3f540f8c09cf00b4d114e4d55ecb4ed420ff5fe1a578250 "$cache/musl-dev.deb" \
    974601caf67d28c03fd6d554a87aa1603e760a3d0f853dffee8a448fd6be3aa2 "$cache/$pin.tar.gz" | sha256sum --check
tmp=$(mktemp -d "$root/.cache/resources.XXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
dpkg-deb -x "$cache/musl-dev.deb" "$tmp/musl"
tar xzf "$native" -C "$tmp" --no-same-owner
if [[ "$expected" == "$previous" ]]; then
    echo "Milvus Local with Milvus v3.0.8 CPU libraries." > "$tmp/kit/base/notices/ABOUT"
fi
python3 -BS build/public_headers.py --headers "$tmp/kit/headers" --offline
for item in musl kit; do
    if [[ -e "$root/.cache/$item" ]]; then mv -T "$root/.cache/$item" "$tmp/$item.old"; fi
    mv "$tmp/$item" "$root/.cache/$item"
done
python3 -B build/runtime.py
