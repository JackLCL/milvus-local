#!/usr/bin/env bash
# Run on the matching Linux host, using a package authenticated before this test.
set -euo pipefail
umask 077
case "$(uname -sm)" in
    'Linux x86_64') arch=amd64 ;;
    'Linux aarch64'|'Linux arm64') arch=arm64 ;;
    *) exit 2 ;;
esac
pkg=$(realpath -e -- "${1:?supply a verified .run package}")
dir=$(mktemp -d)
trap 'if [[ -x "$dir/home/.local/bin/milvus" ]]; then "$dir/home/.local/bin/milvus" stop >/dev/null || true; fi; rm -rf -- "$dir"' EXIT
unset MILVUS_LOCAL_HOME MILVUS_LOCAL_MIRROR_MODEL MILVUS_LOCAL_LINGUA_URL
export HOME="$dir/home" MILVUS_LOCAL_PORT=auto PATH=/usr/bin:/bin
mkdir "$HOME" "$dir/downloads"
cd "$dir/downloads"
run="./milvus-$arch.run"
cp -- "$pkg" "$run"
chmod +x "$run"
"$run" --help
test ! -e "$HOME/.local"
"$run" ./extracted
test ! -e "$HOME/.local"
"$run" >ready 2>hint
grep -F 'export PATH="$PATH:$HOME/.local/bin"' hint
export PATH="$PATH:$HOME/.local/bin"
cmp ./extracted "$HOME/.local/bin/milvus"
milvus status | cmp - ready
milvus status --json >state
grep -Fq '"ready":true' state
"$run" 2>hint | cmp - ready
test ! -s hint
milvus status --json | cmp - state
mv "$run" "$dir/installer"
milvus stop
milvus | cmp - ready
milvus stop
test ! -e "$HOME/.bashrc"
test ! -e "$HOME/.profile"

# A pre-existing file and a linked installation directory must both survive.
mkdir -p "$dir/other/.local/bin"
echo original >"$dir/other/.local/bin/milvus"
if HOME="$dir/other" "$dir/installer"; then exit 1; fi
grep -Fxq original "$dir/other/.local/bin/milvus"
mkdir "$dir/unsafe" "$dir/target"
ln -s "$dir/target" "$dir/unsafe/.local"
if HOME="$dir/unsafe" "$dir/installer"; then exit 1; fi
test ! -e "$dir/target/bin"
