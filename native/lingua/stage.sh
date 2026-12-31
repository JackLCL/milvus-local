#!/usr/bin/env bash
set -euo pipefail
# Only the explicitly selected compact engine gets the ABI-specific code.
[[ $GOARCH == amd64 ]]
here=$(dirname "$0")
pkg=core/cmd/local/lingua
mkdir -p "$pkg"
cp "$here"/{model,assets,upstream}.go "$pkg/"
cp "$here/hook.go.in" "$pkg/hook.go"
cp "$here/hook.cc.in" "$pkg/hook.cc"
cp "$here/pages.cc.in" "$pkg/pages.cc"
cp "$here/pages.go.in" "$pkg/pages.go"
cp core/internal/core/thirdparty/tantivy/tantivy-binding/include/tantivy-binding.h "$pkg/"
sed -i '/^import ($/a\    _ "github.com/milvus-io/milvus/cmd/local/lingua"' core/cmd/local/main.go
