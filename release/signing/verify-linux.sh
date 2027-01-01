#!/usr/bin/env bash
# Verify a single manual download from a trusted installer-tag checkout.
set -euo pipefail
here=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/policy.sh"
(( $# == 2 )) || fail 'usage: verify-linux.sh FILE TRUSTED_INSTALLER_COMMIT'
regular "$1"
require_commit "$2"
name=${1##*/}
manual_tag=v3.0.8-local.3.linux.1
manual_ref="refs/tags/$manual_tag"
identity="https://github.com/$repo/.github/workflows/linux-installers.yml@$manual_ref"
approved="$here/../linux-installers.sha256"
case $name in
    milvus-amd64.run|milvus-arm64.run)
        grep -Fxq -- "$(digest "$1")  $name" "$approved" || fail 'unexpected installer digest' ;;
    SHA256SUMS) cmp "$1" "$approved" || fail 'unexpected package list' ;;
    *) fail 'expected milvus-amd64.run, milvus-arm64.run or SHA256SUMS' ;;
esac
opts=()
if [[ -n ${MILVUS_INSTALLER_BUNDLE:-} ]]; then opts+=(--bundle "$MILVUS_INSTALLER_BUNDLE"); fi
if [[ -n ${MILVUS_TRUSTED_ROOT:-} ]]; then opts+=(--custom-trusted-root "$MILVUS_TRUSTED_ROOT"); fi
gh attestation verify "$1" --hostname github.com --repo "$repo" \
    --cert-identity "$identity" --cert-oidc-issuer https://token.actions.githubusercontent.com \
    --source-ref "$manual_ref" --source-digest "$2" --signer-digest "$2" \
    --deny-self-hosted-runners --predicate-type "$predicate" "${opts[@]}"
