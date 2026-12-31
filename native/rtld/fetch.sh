#!/usr/bin/env bash
# SPDX-License-Identifier: LGPL-2.1-or-later
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
mode=sources
if [[ ${1:-} == --tools ]]; then mode=tools; shift; fi
[[ $# == 1 ]] || { echo 'usage: fetch.sh [--tools] NEW_DIRECTORY' >&2; exit 2; }
mkdir -- "$1"
cd "$1"
get() {
    local file=$1 url=$2
    curl -qfsSL --proto '=https' --proto-redir '=https' --retry 3 --connect-timeout 15 \
      --max-time 300 -o "$file" "$url"
}
if [[ $mode == tools ]]; then
    base=https://archive.ubuntu.com/ubuntu/pool/main
    get bison.deb "$base/b/bison/bison_3.5.1+dfsg-1_amd64.deb"
    get gawk.deb "$base/g/gawk/gawk_5.0.1+dfsg-1ubuntu0.1_amd64.deb"
    sha256sum -c "$here/TOOLS.sha256"
else
    base='https://launchpad.net/ubuntu/+archive/primary/+sourcefiles/glibc/2.35-0ubuntu3.19'
    for file in glibc_2.35-0ubuntu3.19.{dsc,debian.tar.xz} glibc_2.35.orig.tar.xz{,.asc}; do
        get "$file" "$base/$file"
    done
    sed -n 's|  sources/|  |p' "$here/SOURCES.sha256" | sha256sum -c -
fi
