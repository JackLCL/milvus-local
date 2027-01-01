#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/policy.sh"
[[ $# == 2 ]] || fail 'usage: preflight.sh DIR APPROVED_SHA256SUMS_ALL_DIGEST'
check_assets "$1" "$2" prepare
printf 'Approved release manifest and exact asset set verified.\n' >&2
