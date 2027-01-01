#!/usr/bin/env bash
# Verify the single statement containing the manifest and all its subjects.
set -euo pipefail
here=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/policy.sh"
mode=full
case ${1:-} in
    --runtime-only) mode=runtime; shift ;;
    --arm64-runtime-only) mode=runtime-arm64; shift ;;
esac
(( $# == 2 || $# == 3 )) || fail 'usage: verify-release.sh [--runtime-only|--arm64-runtime-only] DIR TRUSTED_COMMIT [APPROVED_MANIFEST_DIGEST]'
require_commit "$2"
[[ -d $1 && ! -L $1 ]] || fail 'invalid release directory'
dir=$(cd -P -- "$1" && pwd)
commit=$2
regular "$dir/SHA256SUMS.all"
regular "$dir/bundle.jsonl"
[[ $(stat -c %s -- "$dir/bundle.jsonl") -le 16777216 ]] || fail 'oversized proof'
approved=$(digest "$dir/SHA256SUMS.all")
if [[ $# == 3 && $approved != "$3" ]]; then fail 'manifest differs from approval'; fi
check_assets "$dir" "$approved" "$mode"
command -v gh >/dev/null || fail 'install a trusted GitHub CLI with attestation verification'
opts=()
if [[ -n ${MILVUS_TRUSTED_ROOT:-} ]]; then
    regular "$MILVUS_TRUSTED_ROOT"
    root=$(realpath -e -- "$MILVUS_TRUSTED_ROOT")
    [[ $MILVUS_TRUSTED_ROOT == /* && $root != "$dir/"* ]] || fail 'use an absolute trusted root outside of release assets'
    opts+=(--custom-trusted-root "$root")
fi
filter=$(sed -e "s/@COMMIT@/$commit/g" -e "s/@MANIFEST@/$approved/g" "$here/verification.jq")
verified=$(GH_NO_UPDATE_NOTIFIER=1 gh attestation verify "$dir/SHA256SUMS.all" \
    --hostname github.com --repo "$repo" --bundle "$dir/bundle.jsonl" \
    --cert-identity "https://github.com/$workflow" \
    --cert-oidc-issuer https://token.actions.githubusercontent.com \
    --source-ref "$ref" --source-digest "$commit" --signer-digest "$commit" \
    --deny-self-hosted-runners --predicate-type "$predicate" \
    "${opts[@]}" --format json --jq "$filter") || fail 'GitHub attestation verification failed'
[[ -n $verified ]] || fail 'no verified release statement'
expected=$({ cat -- "$dir/SHA256SUMS.all"; printf '%s  SHA256SUMS.all\n' "$approved"; } | sort)
[[ $(printf '%s\n' "$verified" | sort) == "$expected" ]] || fail 'signed subjects do not cover the exact release'
check_assets "$dir" "$approved" "$mode"
printf 'Verified release %s, commit %s, manifest %s, scope %s.\n' "$tag" "$commit" "$approved" "$mode" >&2
