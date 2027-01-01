#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
tmp=$(mktemp -d "$PWD/reject.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/home" "$tmp/source" "$tmp/bin"
cat > "$tmp/bin/uname" <<'ARCH'
#!/bin/sh
case "$1" in
-s) echo Linux;;
-m) echo "$ARCH";;
esac
ARCH
cat > "$tmp/bin/getconf" <<'PAGE'
#!/bin/sh
echo "$PAGESIZE"
PAGE
chmod 700 "$tmp/bin/"*
asset=milvus-local-v3.0.8-local.2-linux-arm64.run
script=$PWD/install-arm64.sh
home=$tmp/home
core=$home/.local/bin/milvus
source_dir=$tmp/source
run() {
    env -i HOME="$home" TMPDIR="$tmp" ARCH="${ARCH:-aarch64}" PAGESIZE="${PAGESIZE:-4096}" \
        PATH="$tmp/bin:/usr/bin:/bin" bash "$script" --json "$@"
}
reject() {
    local expected=$1 out
    shift
    if out=$(run "$@"); then echo "unexpected success ($expected)" >&2; exit 1; fi
    printf '%s' "$out" | python3 -IBS -c 'import json,sys; r=json.load(sys.stdin); assert r["status"]=="error" and r["code"]==sys.argv[1] and r["ready"] is False, r' "$expected"
    printf 'Rejected %s\n' "$expected"
}
ARCH=x86_64 reject platform
PAGESIZE=16384 reject pagesize
PAGESIZE=65536 reject pagesize
reject usage --source
reject usage --bad-option
reject source --source http://example.org/release
reject source --source https://name:pass@example.org/release
reject source --source 'https://host/?secret'
reject source --source ftp://localhost/dir
[[ ! -e $home/.local ]]
chmod 777 "$home"
reject home --source "$source_dir"
chmod 700 "$home"
ln -s -- "$tmp" "$home/.local"
reject home --source "$source_dir"
unlink -- "$home/.local"
reject source --source "$source_dir"
ln -s -- "$tmp/missing-asset" "$source_dir/$asset"
reject source --source "$source_dir"
unlink -- "$source_dir/$asset"
echo short > "$source_dir/$asset"
reject checksum --source "$source_dir"
truncate -s 88907192 "$source_dir/$asset"
reject checksum --source "$source_dir"
[[ ! -e $core && -z $(find "$home/.local/bin" -mindepth 1 -print -quit) ]]
echo untouched > "$tmp/preserve"
ln -s -- "$tmp/preserve" "$core"
reject conflict --source "$source_dir"
[[ -L $core && $(cat "$tmp/preserve") == untouched ]]
unlink -- "$core"
echo 'do not overwrite' >"$core"
chmod 700 "$core"
reject conflict --source "$source_dir"
[[ $(cat "$core") == 'do not overwrite' ]]
truncate -s 546454960 "$core"
before=$(stat -c '%i:%Y:%s' "$core")
reject conflict --source "$source_dir"
[[ $(stat -c '%i:%Y:%s' "$core") == "$before" ]]
echo 'PASS unmodified ARM64 installer: rejection, integrity and conflict checks'
