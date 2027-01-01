#!/usr/bin/env bash
# Export the two original signed packages from a complete release archive.
set -euo pipefail
umask 077
here=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/signing/policy.sh"
(( $# == 3 )) || fail 'usage: stage-linux.sh ARCHIVE TRUSTED_COMMIT NEW_DIRECTORY'
archive=$(cd -P -- "$1" && pwd)
bash "$here/signing/verify-release.sh" "$archive" "$2" "$(cat "$here/approved-manifest.sha256")"
regular "$archive/$asset"
regular "$archive/$arm_asset"

# Never mix the download checksums with the archive's installer checksums.
mkdir -- "$3"
cd -P -- "$3"
cp -- "$archive/$asset" "$archive/$arm_asset" .
awk -v x86="$asset" -v arm="$arm_asset" '$2 == x86 || $2 == arm' "$archive/SHA256SUMS.all" > SHA256SUMS
sha256sum -- "$asset" "$arm_asset" | cmp - SHA256SUMS
