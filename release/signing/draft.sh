#!/usr/bin/env bash
# CI only. Never create, publish, overwrite or delete a release.
set -euo pipefail
umask 077
here=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/policy.sh"
[[ $# == 2 ]] || fail 'usage: draft.sh fetch|attach DIR'
[[ ${GITHUB_REPOSITORY:-} == "$repo" && ${GITHUB_REF:-} == "$ref" && ${GITHUB_EVENT_NAME:-} == push ]] ||
    fail 'draft operations are restricted to the release tag workflow'
require_commit "$GITHUB_SHA"
dir=$2
pin="$here/../approved-manifest.sha256"
regular "$pin"
approved=$(cat -- "$pin")
[[ $approved =~ ^[0-9a-f]{64}$ ]] && printf '%s\n' "$approved" | cmp -s - "$pin" ||
    fail 'approval must be one lowercase SHA-256 line'
snapshot() {
    local meta
    [[ $(gh api "repos/$repo/commits/$tag" --jq .sha) == "$GITHUB_SHA" ]] || fail 'tag no longer points at this commit'
    meta=$(gh release view "$tag" --repo "$repo" --json 'databaseId,isDraft,tagName,assets')
    jq -e --arg tag "$tag" '
        .isDraft == true and .tagName == $tag and (.databaseId > 0) and
        (.assets | length) >= 4 and (.assets | length) <= 1025 and
        (.assets | map(.name) | unique | length) == (.assets | length) and
        all(.assets[]; .state == "uploaded" and .size > 0 and
            (.name | test("\\A[A-Za-z0-9][A-Za-z0-9._+-]{0,199}\\z")) and
            (.digest | test("\\Asha256:[a-f0-9]{64}\\z")))' <<<"$meta" >/dev/null ||
        fail 'expected a draft with safe, fully uploaded and checksummed assets'
    printf '%s' "$meta"
}
compare_assets() {
    local remote local_hashes
    remote=$(jq -r '.assets[] | (.digest[7:] + "  " + .name)' <<<"$1" | sort)
    local_hashes=$(cd -- "$dir" && sha256sum -- * | sort)
    [[ $remote == "$local_hashes" ]] || fail 'draft assets differ from the verified files'
}
case "$1" in
    fetch)
        meta=$(snapshot)
        jq -e 'all(.assets[]; .name != "bundle.jsonl")' <<<"$meta" >/dev/null || fail 'draft already contains a proof'
        mkdir -m 700 -- "$dir"
        gh release download "$tag" --repo "$repo" --dir "$dir"
        check_assets "$dir" "$approved" prepare
        compare_assets "$meta"
        printf 'approval=%s\ndraft-id=%s\n' "$approved" "$(jq -r .databaseId <<<"$meta")" >>"$GITHUB_OUTPUT"
        ;;
    attach)
        bash "$here/verify-release.sh" "$dir" "$GITHUB_SHA" "$approved"
        meta=$(snapshot)
        [[ $(jq -r .databaseId <<<"$meta") == "$DRAFT_ID" ]] || fail 'draft changed'
        jq -e 'all(.assets[]; .name != "bundle.jsonl")' <<<"$meta" >/dev/null || fail 'proof already present'
        # Compare the reviewed assets once more immediately before adding the proof.
        with_proof=$(jq --arg hash "sha256:$(digest "$dir/bundle.jsonl")" \
            '.assets += [{name:"bundle.jsonl",digest:$hash}]' <<<"$meta")
        compare_assets "$with_proof"
        gh release upload "$tag" "$dir/bundle.jsonl" --repo "$repo"
        after=$(snapshot)
        [[ $(jq -r .databaseId <<<"$after") == "$DRAFT_ID" ]] || fail 'draft changed'
        compare_assets "$after"
        printf 'Verified draft and proof. Publication remains a separate operation.\n'
        ;;
    *) fail 'expected fetch or attach' ;;
esac
