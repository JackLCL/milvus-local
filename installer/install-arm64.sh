#!/usr/bin/env bash
# Milvus Local v3.0.8-local.2 for Linux ARM64 with 4 KiB pages.
set -euo pipefail
umask 077
unset CDPATH
export LC_ALL=C
json=0 work=''
readonly release='https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2'
readonly asset='milvus-local-v3.0.8-local.2-linux-arm64.run'
readonly model='lingua-3.0.8-arm64.bin'
readonly archive_size=88907192 archive_sha=24235676e05881505d57db3776a661111314562b9fb409fe185c44470b559787
readonly engine_size=546454960 engine_sha=3cc9d989fdf2def24a2eb858f4d396f672cc4f9be97f2c2f366d376adae3d477

fail() {
    if [[ $json == 1 ]]; then
        printf '{"status":"error","ready":false,"code":"%s","message":"%s"}\n' "$1" "$2"
    else
        printf 'Milvus Local [%s] %s\n' "$1" "$2" >&2
    fi
    exit 1
}

check_file() {
    local digest
    [[ -f $1 && ! -L $1 && $(stat -c %s -- "$1") == "$2" ]] || return 1
    if command -v sha256sum >/dev/null; then
        digest=$(sha256sum <"$1") || return 1
    else
        digest=$(openssl dgst -sha256 -r <"$1") || return 1
    fi
    [[ ${digest%% *} == "$3" ]]
}

cleanup() {
    if [[ -n $work ]]; then
        rm -f -- "$work/package.run"
        rmdir -- "$work"
        work=''
    fi
}

page_size() {
    local field value unit
    if command -v getconf >/dev/null && value=$(getconf PAGESIZE 2>/dev/null); then
        [[ $value == 4096 ]]
        return
    fi
    while read -r field value unit; do
        if [[ $field == KernelPageSize: ]]; then
            [[ $value == 4 && $unit == kB ]]
            return
        fi
    done < /proc/self/smaps
    return 1
}

local_mirror() {
    local path=$1
    path=${path//%/%25}
    path=${path//#/%23}
    path=${path//\?/%3F}
    path=${path// /%20}
    printf 'file://%s/%s' "$path" "$model"
}

fetch() {
    local url="$base/$asset" target="$work/package.run"
    local -a flags=(-q --globoff --fail --show-error --silent --connect-timeout 15
                    --max-time 600 --max-filesize "$archive_size" --output "$target")
    case "$kind" in
        https)
            curl "${flags[@]}" --location --max-redirs 5 --proto '=https' --proto-redir '=https' -- "$url" ||
                fail download 'HTTPS package download failed.' ;;
        loopback)
            curl "${flags[@]}" --noproxy '*' --proto '=http' -- "$url" ||
                fail download 'Loopback package download failed.' ;;
        local)
            [[ -f $url && ! -L $url ]] || fail source 'Expected the ARM64 package in the source directory.'
            [[ $(stat -c %s -- "$url") == "$archive_size" ]] || fail checksum 'Unexpected package size.'
            cp -- "$url" "$target" || fail source 'Cannot read the local package.' ;;
    esac
    check_file "$target" "$archive_size" "$archive_sha" || fail checksum 'Unexpected ARM64 package size or SHA-256.'
    chmod 700 -- "$target" && "$target" "$bin" ||
        fail extract 'Cannot install Milvus. Check disk space and permissions.'
}

main() {
    local arg mode dir home bin base='' kind='' source_model="$release/$model"
    local https='^https://([a-zA-Z0-9.-]+|\[[a-fA-F0-9:]+\])(:[0-9]{1,5})?(/[^?#[:space:]]*)?$'
    local loopback='^http://(127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?(/[^?#[:space:]]*)?$'
    local -a start_args=()
    for arg in "$@"; do
        if [[ $arg == --json ]]; then json=1; start_args=(--json); fi
    done
    while (( $# )); do
        case "$1" in
            --json) shift ;;
            --source)
                [[ $# -ge 2 && -n $2 ]] || fail usage 'Expected a directory or mirror URL.'
                base=$2; shift 2 ;;
            -h|--help)
                echo 'Usage: bash install-arm64.sh [--json] [--source DIR_OR_BASE_URL]'
                return ;;
            *) fail usage 'Usage: bash install-arm64.sh [--json] [--source DIR_OR_BASE_URL]' ;;
        esac
    done
    [[ $(uname -s) == Linux && $(uname -m) =~ ^(aarch64|arm64)$ ]] ||
        fail platform 'This package requires Linux ARM64.'
    page_size || fail pagesize 'This package requires a 4096-byte Linux page size.'
    [[ ${HOME:-} == /* && $HOME != / && -d $HOME ]] ||
        fail home 'Set HOME to an existing absolute user directory.'
    home=${HOME%/}
    bin="$home/.local/bin/milvus"
    if [[ -z $base ]]; then
        base=$release
        if [[ -n ${BASH_SOURCE[0]:-} && -f ${BASH_SOURCE[0]} ]]; then
            dir=$(dirname -- "${BASH_SOURCE[0]}")
            if [[ -e "$dir/$asset" || -L "$dir/$asset" ]]; then base=$dir; fi
        fi
    fi
    if [[ $base =~ $https ]]; then
        kind=https; base=${base%/}; source_model="$base/$model"
    elif [[ $base =~ $loopback ]]; then
        kind=loopback; base=${base%/}; source_model="$base/$model"
    elif [[ $base == *://* || ! -d $base || $base == *[[:cntrl:]]* ]]; then
        fail source 'Use a directory, HTTPS mirror or literal loopback HTTP address.'
    else
        kind=local
        base=$(realpath -e -- "$base") || fail source 'Cannot resolve source directory.'
        # The signature verifier stages the installer alone in a temporary directory.
        # Only a complete local model mirror should override the release URLs.
        if [[ -f "$base/$model" && -f "$base/lindera-ipadic-3.0.8-arm64.bin.gz" &&
              -f "$base/lindera-ko-dic-3.0.8-arm64.bin.gz" ]]; then
            source_model=$(local_mirror "$base")
        fi
    fi
    for dir in "$home" "$home/.local" "$home/.local/bin"; do
        if [[ ! -e $dir && ! -L $dir ]]; then
            mkdir -- "$dir" 2>/dev/null || [[ -d $dir ]] || fail home 'Cannot create the user bin directory.'
        fi
        [[ -d $dir && ! -L $dir && -O $dir && $(realpath -e -- "$dir") == "$dir" ]] ||
            fail home 'Use owned directories without symlinks.'
        mode=$(stat -c %a -- "$dir") || fail home 'Cannot inspect directory mode.'
        (( (8#$mode & 0022) == 0 )) || fail home 'Installation directories must not be writable by other users.'
    done
    if [[ ! -e $bin && ! -L $bin ]]; then
        work=$(mktemp -d -- "$home/.local/bin/.install-XXXXXXXX") || fail home 'Cannot stage the package.'
        trap cleanup EXIT
        trap 'exit 130' INT
        trap 'exit 143' TERM
        fetch
        cleanup
    fi
    [[ -f $bin && ! -L $bin && -O $bin && $(stat -c '%a:%h' -- "$bin") == 700:1 ]] &&
        check_file "$bin" "$engine_size" "$engine_sha" ||
        fail conflict 'Refusing to run or replace a different or unsafe file at ~/.local/bin/milvus.'
    export MILVUS_LOCAL_LINGUA_URL="${MILVUS_LOCAL_LINGUA_URL:-$source_model}"
    if [[ $json == 0 ]]; then printf 'CLI: %s\n' "$bin" >&2; fi
    exec "$bin" "${start_args[@]}"
}

main "$@" </dev/null
