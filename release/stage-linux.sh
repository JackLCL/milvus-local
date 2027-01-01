#!/usr/bin/env bash
# Keep the attested archive and the two self-installing Linux downloads distinct.
set -euo pipefail
umask 077
here=$(cd -P -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$here/signing/policy.sh"
(( $# == 5 )) || fail 'usage: stage-linux.sh ARCHIVE TRUSTED_COMMIT AMD64_RUN ARM64_RUN NEW_DIRECTORY'
archive=$(cd -P -- "$1" && pwd)
bash "$here/signing/verify-release.sh" "$archive" "$2" "$(cat "$here/approved-manifest.sha256")"
regular "$3"
regular "$4"

# Only the launcher changed. Compare every byte after each archived decoder,
# including the original integrity fields, engine hash and compressed streams.
check_payload() {
    local original=$1 manual=$2 offset=$3 bytes skip
    regular "$original"
    bytes=$(( $(stat -c %s -- "$original") - offset ))
    skip=$(( $(stat -c %s -- "$manual") - bytes ))
    (( bytes > 64 && skip > 0 )) || fail 'invalid installer size'
    cmp -- "$original" "$manual" "$offset" "$skip" || fail 'installer payload changed'
}
check_payload "$archive/$asset" "$3" 152472
check_payload "$archive/$arm_asset" "$4" 148608
mkdir -- "$5"
install -m 700 -- "$3" "$5/milvus-amd64.run"
install -m 700 -- "$4" "$5/milvus-arm64.run"
cd -P -- "$5"
sha256sum -- milvus-amd64.run milvus-arm64.run > SHA256SUMS
cmp SHA256SUMS "$here/linux-installers.sha256" || fail 'unapproved installer digests'
