#!/usr/bin/env bash
# Prepare a project-private copy without changing the shared Go module cache.
set -euo pipefail
cd "$(dirname "$0")"
export GOWORK=off
dest=../.cache/storage
[[ ! -L ../.cache && ! -L "$dest" && ! -L "$dest/fs" ]]
mkdir -p "$dest"
exec 7>"$dest/prepare.lock"
flock 7
tmp=$(mktemp -d "$dest/build.XXXXXXXX")
trap 'chmod -R u+w "$tmp"; rm -rf -- "$tmp"' EXIT
go mod download -json github.com/go-faster/fs@v0.15.0 >"$tmp/module.json"
src=$(python3 - "$tmp/module.json" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    module = json.load(f)
if module.get("Sum") != "h1:n2zUvTGAozVMMLHi4GY1NpDVYknOque/0d34RD5DtwQ=":
    sys.exit("go-faster/fs checksum mismatch")
print(module["Dir"])
PY
)
cp -R "$src" "$tmp/fs"
chmod -R u+w "$tmp/fs"
(cd "$tmp/fs" && patch --batch --fuzz=0 --quiet -p1) < fs.patch
# Depend only on the embedded server. The upstream CLI and test dependency
# lists would otherwise upgrade unrelated Milvus SDKs through Go MVS.
sed -e 's@^module .*@module github.com/go-faster/fs@' -e '/github.com\/go-faster\/fs v/d' -e '/github.com\/minio\//d' -e '/^replace /d' go.mod > "$tmp/fs/go.mod"
if [[ -d "$dest/fs" ]]; then
  if diff -qr "$dest/fs" "$tmp/fs" >/dev/null; then exit 0; fi
  mv "$dest/fs" "$tmp/previous"
fi
mv "$tmp/fs" "$dest/fs"
