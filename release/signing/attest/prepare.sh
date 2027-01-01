#!/usr/bin/env bash
set -euo pipefail
umask 077
source "$(dirname -- "${BASH_SOURCE[0]}")/../policy.sh"
[[ "${GITHUB_REPOSITORY:-}" == "$repo" && "${GITHUB_REPOSITORY_ID:-}" == "$repo_id" &&
    "${GITHUB_REPOSITORY_OWNER_ID:-}" == "$owner_id" && "${GITHUB_EVENT_NAME:-}" == push &&
    "${GITHUB_REF:-}" == "$ref" && "${ML_WORKFLOW_REF:-}" == "$workflow" &&
    "${ML_RUNNER_ENVIRONMENT:-}" == github-hosted && "${GITHUB_SERVER_URL:-}" == https://github.com &&
    "${ML_WORKFLOW_SHA:-}" == "${GITHUB_SHA:-}" ]] || fail 'wrong signer, source repository, event, tag, workflow or runner'
require_commit "$GITHUB_SHA"
[[ $(git rev-parse HEAD) == "$GITHUB_SHA" ]] || fail 'checkout does not match signing commit'
check_assets "$RELEASE_DIR" "$APPROVED_SHA256" prepare
subjects=$(mktemp -- "$RUNNER_TEMP/milvus-subjects-XXXXXXXX")
# The GitHub action reads an immutable snapshot in runner temp, never a glob in dist.
cat -- "$RELEASE_DIR/SHA256SUMS.all" > "$subjects"
[[ $(digest "$subjects") == "$APPROVED_SHA256" ]] || fail 'manifest changed during preflight'
printf '%s  SHA256SUMS.all\n' "$APPROVED_SHA256" >> "$subjects"
chmod 400 -- "$subjects"
printf 'subjects=%s\n' "$subjects" >> "$GITHUB_OUTPUT"
