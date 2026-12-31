#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-2.1-or-later
# This checks signatures against pinned public fingerprints. Review the trust
# and expiry of the keys independently. Run only on the complete source set.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
sha256sum -c SOURCES.sha256
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export GNUPGHOME="$work" LC_ALL=C
uploader=50C4A0DDCF31E452CEB19B516569D855A744BE93
upstream=7273542B39962DF7B299931416792B4EA25340F8
if [[ -n ${UBUNTU_UPLOADER_KEY:-} ]]; then
    cp "$UBUNTU_UPLOADER_KEY" "$work/uploader.asc"
else
    curl -qfsSL --proto '=https' --proto-redir '=https' --max-time 60 \
      "https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x$uploader" -o "$work/uploader.asc"
fi
tar -xOJf sources/glibc_2.35-0ubuntu3.19.debian.tar.xz debian/upstream/signing-key.asc >"$work/upstream.asc"
check() {
    local name=$1 key=$2
    shift 2
    gpg --no-options --batch --dearmor -o "$work/$name.gpg" "$work/$name.asc"
    gpgv --keyring "$work/$name.gpg" --status-fd 1 "$@" >"$work/$name.status"
    grep -F "[GNUPG:] VALIDSIG $key " "$work/$name.status"
    if grep -qE 'KEYEXPIRED|EXPKEYSIG' "$work/$name.status"; then
      echo "Historical signature. The included $name key is expired. Review key validity before distribution." >&2
    fi
}
check uploader "$uploader" sources/glibc_2.35-0ubuntu3.19.dsc
check upstream "$upstream" sources/glibc_2.35.orig.tar.xz.asc sources/glibc_2.35.orig.tar.xz
