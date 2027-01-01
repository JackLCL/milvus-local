#!/usr/bin/env bash
# Fetch the optional official test tool only. No root access or PATH changes.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../../.."
[[ $(uname -sm) == 'Linux x86_64' ]] || { echo 'Linux amd64 only' >&2; exit 1; }
[[ ! -L .cache && ! -L .cache/backup-tool ]]
mkdir -p .cache/backup-tool
cd .cache/backup-tool
verify() {
    printf '%s  %s\n' 272c42d4098a83fb6f77bb8d00c586ba1e9d5565a42be285229114c1b1be1677 "$1" | sha256sum -c -
}
verify_archive() {
    printf '%s  %s\n' dd4c2a6181aba2b9c65b34d29f7cb9d23d425c6c60c9a0e1105377a68b972a1b "$1" | sha256sum -c -
}
if [[ -f milvus-backup && -f backup.tgz ]]; then
    verify milvus-backup
    verify_archive backup.tgz
    exit
fi
temp=$(mktemp -d ./fetch.XXXXXXXX)
trap 'for f in "$temp"/*; do if [[ -f "$f" ]]; then unlink "$f"; fi; done; rmdir "$temp"' EXIT
curl -q --proto '=https' --proto-redir '=https' -fsSL --retry 2 \
  https://github.com/zilliztech/milvus-backup/releases/download/v0.6.4/milvus-backup_0.6.4_Linux_x86_64.tar.gz -o "$temp/release"
verify_archive "$temp/release"
tar -xzf "$temp/release" -C "$temp" milvus-backup
verify "$temp/milvus-backup"
mv -T "$temp/milvus-backup" milvus-backup
mv -T "$temp/release" backup.tgz
