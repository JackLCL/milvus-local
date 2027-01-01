#!/usr/bin/env bash
# Select the pinned Linux installer. Each installer verifies its package and executable.
set -euo pipefail
umask 077

fail() {
    if [[ $json == 1 ]]; then
        printf '{"status":"error","ready":false,"code":"%s","message":"%s"}\n' "$1" "$2"
    else
        printf 'Milvus Local [%s] %s\n' "$1" "$2" >&2
    fi
    exit 1
}

# The piped installer runs in a child shell. Check the command the user
# would get without modifying their PATH or shell startup files.
command_hint() {
    local cli
    if ! cli=$(command -v milvus); then
        printf '%s\n' 'To use milvus in this terminal, run' '  export PATH="$PATH:$HOME/.local/bin"'
    elif [[ $cli -ef "$HOME/.local/bin/milvus" ]]; then
        printf '%s\n' "Next time, just run 'milvus'."
    else
        printf '%s\n' 'Another command is named milvus. Use ~/.local/bin/milvus for Milvus Local.'
    fi
}

main() {
    local release='https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3'
    local json=0 arg installer expected digest
    for arg in "$@"; do
        case "$arg" in
            --json) json=1 ;;
            -h|--help)
                echo 'Usage: bash install-linux.sh [--json] [--source DIR_OR_BASE_URL]'
                return ;;
        esac
    done

    case "$(uname -s)/$(uname -m)" in
        Linux/x86_64)
            installer=install.sh
            expected=e68dbb6eaf06dc9d6e3b6ee12ee313f9d1e3cdc9ac6c26f009b04075e56ad4fc ;;
        Linux/aarch64|Linux/arm64)
            installer=install-arm64.sh
            expected=6aa3ce58567186f438a6ac47aaec5f7b37d372f3770117195b638c0e3e9c167b ;;
        *) fail platform 'Milvus Local requires Linux on x86-64 or ARM64.' ;;
    esac

    work=$(mktemp -d -- "${TMPDIR:-/tmp}/milvus-local.XXXXXXXX") ||
        fail temporary 'Cannot create a temporary installer directory.'
    local script="$work/installer"
    trap 'rm -f -- "$work/installer" "$work/stderr"; rmdir -- "$work"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    curl -qfsSL --proto '=https' --proto-redir '=https' --globoff --max-redirs 5 \
        --connect-timeout 15 --max-time 60 --max-filesize 65536 --output "$script" -- "$release/$installer" ||
        fail download 'Cannot download the Linux installer from GitHub.'

    if command -v sha256sum >/dev/null; then
        digest=$(sha256sum <"$script") || fail checksum 'Cannot compute SHA-256.'
    else
        digest=$(openssl dgst -sha256 -r <"$script") || fail checksum 'Install sha256sum or OpenSSL.'
    fi
    [[ ${digest%% *} == "$expected" ]] || fail checksum 'Installer SHA-256 mismatch.'

    # A saved x86-64 installer otherwise looks for the package beside itself.
    if [[ $json == 1 ]]; then
        bash "$script" --source "$release" "$@"
        return
    fi

    # Only the verified CLI reports this startup error. Its .3 retry hint
    # assumes that "milvus" resolves to the just-installed executable.
    local rc=0
    bash "$script" --source "$release" "$@" 2>"$work/stderr" || rc=$?
    local error
    error=$(<"$work/stderr")
    if [[ $error == 'Milvus Local [port_unavailable] '* ]]; then
        error=${error/'MILVUS_LOCAL_PORT=auto milvus --json'/'MILVUS_LOCAL_PORT=auto ~/.local/bin/milvus'}
    fi
    if [[ -n $error ]]; then printf '%s\n' "$error" >&2; fi
    if (( rc == 0 )); then command_hint >&2; fi
    return "$rc"
}

main "$@" </dev/null
