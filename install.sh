#!/usr/bin/env bash
# Developer source build only. For the prebuilt Linux package use install-linux.sh.
set -euo pipefail
umask 077

install_from_source() (
    local revision=4298071bebd5e843fcd9234f74519804c523599e  # v3.0.8-local.3
    local repo=https://github.com/JackLCL/milvus-local
    local tool
    local -a missing=()
    echo "Developer source build (Linux x86-64). For the prebuilt package see $repo#install-and-start" >&2
    if [[ ${1:-} == --help || ${1:-} == -h ]]; then
        echo 'Usage: bash install.sh [--json]'
        return
    fi
    if [[ $# -gt 1 || ( $# -eq 1 && $1 != --json ) ]]; then
        echo 'Usage: bash install.sh [--json]' >&2
        exit 2
    fi
    if [[ $(uname -sm) != 'Linux x86_64' ]]; then
        echo 'This source build requires Linux x86-64.' >&2
        exit 1
    fi
    for tool in git curl make gcc g++ go uv python3 docker patch pkg-config sha256sum; do
        command -v "$tool" >/dev/null || missing+=("$tool")
    done
    if (( ${#missing[@]} )); then
        printf 'Missing build tools: %s\nSee %s/blob/main/BUILD.md#prerequisites\n' "${missing[*]}" "$repo" >&2
        exit 1
    fi
    if ! python3 -IBS -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
        echo 'The build scripts require Python 3.9 or newer. Tested with Python 3.11.' >&2
        exit 1
    fi
    if ! docker info >/dev/null 2>&1; then
        echo 'The source build needs access to Docker for the Milvus CPU image.' >&2
        exit 1
    fi

    echo 'Building Milvus Local from source. Allow tens of GiB of temporary disk space.' >&2
    unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_OBJECT_DIRECTORY
    # Keep the path in this subshell so EXIT can use it after a failed command.
    work=$(mktemp -d "${TMPDIR:-/tmp}/milvus-local.XXXXXXXX")
    trap 'rm -rf -- "$work"' EXIT
    git init --quiet "$work"
    GIT_TERMINAL_PROMPT=0 git -C "$work" fetch --quiet --depth=1 --no-tags "$repo.git" "$revision"
    git -C "$work" checkout --quiet --detach "$revision"
    make --no-print-directory -C "$work" install
    echo 'Check status with ~/.local/bin/milvus status' >&2
)

install_from_source "$@" </dev/null
