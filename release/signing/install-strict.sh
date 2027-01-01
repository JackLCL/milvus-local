#!/usr/bin/env bash
# Run from an independently trusted source checkout. Never execute a fetched verifier.
set -euo pipefail
umask 077
here=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/policy.sh"
(( $# == 1 || $# == 2 )) || fail 'usage: install-strict.sh TRUSTED_COMMIT [--json]'
require_commit "$1"
commit=$1
shift
if (( $# )); then [[ $1 == --json ]] || fail 'expected --json'; fi
for tool in curl gh sha256sum; do command -v "$tool" >/dev/null || fail "missing $tool"; done
tmp=$(mktemp -d -- "${TMPDIR:-/tmp}/milvus-verified.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
download() {
    curl -qfsSL --proto '=https' --proto-redir '=https' --globoff --connect-timeout 15 \
        --max-time 600 --max-redirs 5 --max-filesize "$2" --output "$tmp/$1" -- "$origin/$1"
    regular "$tmp/$1"
    [[ $(stat -c %s -- "$tmp/$1") -le $2 ]] || fail 'oversized release asset'
}
case $(uname -sm) in
    "Linux x86_64") package=$asset; installer=install.sh; verify_mode=--runtime-only ;;
    "Linux aarch64"|"Linux arm64") package=$arm_asset; installer=install-arm64.sh; verify_mode=--arm64-runtime-only ;;
    *) fail 'expected Linux on x86-64 or ARM64' ;;
esac
download SHA256SUMS.all 524288
download bundle.jsonl 16777216
download SHA256SUMS 4096
download "$installer" 131072
download "$package" 134217728
bash "$here/verify-release.sh" "$verify_mode" "$tmp" "$commit"
printf 'Verified package SHA256: %s\n' "$(digest "$tmp/$package")" >&2
bash "$tmp/$installer" --source "$tmp" "$@" </dev/null
