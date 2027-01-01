# Shared policy for trusted release tooling. Never source files from the asset directory.
readonly repo=JackLCL/milvus-local tag=v3.0.8-local.3
readonly ref="refs/tags/$tag" asset="milvus-local-$tag-linux-amd64.run"
readonly arm_asset="milvus-local-$tag-linux-arm64.run"
readonly workflow="$repo/.github/workflows/release.yml@$ref"
readonly predicate="https://github.com/$repo/releases/attestation/v1"
readonly origin="https://github.com/$repo/releases/download/$tag"
readonly repo_id=1519140513 owner_id=53512883
export LC_ALL=C
unset CDPATH GLOBIGNORE
set +f
shopt -u nocasematch
fail() { printf 'Milvus Local release verification failed: %s\n' "$*" >&2; exit 1; }
digest() {
    local actual
    actual=$(sha256sum <"$1") || fail 'cannot hash file'
    printf '%s' "${actual%% *}"
}
require_commit() { [[ $1 =~ ^[0-9a-f]{40}$ && $1 != 0000000000000000000000000000000000000000 ]] || fail 'expected an independently trusted full Git commit'; }
regular() { [[ -f $1 && -s $1 && ! -L $1 ]] || fail "missing, empty or unsafe asset: $1"; }
# In runtime mode verify the whole signed list, download and hash only the actual install inputs.
check_assets() (
    local dir=$1 approved=$2 mode=$3 name hash checksum
    local -A files=()
    [[ $approved =~ ^[0-9a-f]{64}$ ]] || fail 'expected a pre-approved SHA256SUMS.all digest'
    [[ -d $dir && ! -L $dir ]] || fail 'expected a real directory'
    cd -P -- "$dir"
    regular SHA256SUMS.all
    [[ $(stat -c %s -- SHA256SUMS.all) -le 524288 ]] || fail 'oversized manifest'
    [[ $(digest SHA256SUMS.all) == "$approved" ]] || fail 'manifest does not match approval'
    [[ $mode == prepare || $mode == full || $mode == runtime || $mode == runtime-arm64 ]] || fail 'unknown check mode'
    # Bash read ignores NUL, so explicitly exclude it and require a final LF.
    cmp -s SHA256SUMS.all <(tr -d '\000' < SHA256SUMS.all) || fail 'binary manifest'
    [[ $(tail -c 1 SHA256SUMS.all | wc -l) -eq 1 ]] || fail 'manifest needs a final newline'
    while IFS= read -r checksum; do
        [[ $checksum =~ ^([0-9a-f]{64})\ \ ([a-zA-Z0-9][a-zA-Z0-9._+-]{0,199})$ ]] || fail 'invalid checksum record or asset name'
        hash=${BASH_REMATCH[1]}; name=${BASH_REMATCH[2]}
        [[ $name != SHA256SUMS.all && $name != bundle.jsonl && ! ${files[$name]+set} ]] || fail 'duplicate or reserved asset'
        files[$name]=$hash
        (( ${#files[@]} <= 1023 )) || fail 'too many subjects'
    done < SHA256SUMS.all
    for name in install.sh "$asset" SHA256SUMS; do
        [[ ${files[$name]+set} ]] || fail "missing required entry: $name"
    done
    shopt -s dotglob nullglob
    for name in *; do
        regular "$name"
        if [[ $name == SHA256SUMS.all ]]; then continue; fi
        if [[ $name == bundle.jsonl && $mode != prepare ]]; then continue; fi
        [[ $name =~ ^[a-zA-Z0-9][a-zA-Z0-9._+-]{0,199}$ ]] || fail 'invalid directory entry'
        [[ ${files[$name]+set} ]] || fail "not in approved manifest: $name"
        [[ $(digest "$name") == "${files[$name]}" ]] || fail "digest mismatch: $name"
    done
    if [[ $mode == full || $mode == prepare ]]; then
        for name in "${!files[@]}"; do regular "$name"; done
    fi
    [[ $mode == prepare ]] || regular bundle.jsonl
    regular SHA256SUMS
    if [[ $mode == runtime-arm64 ]]; then
        regular install-arm64.sh
        regular "$arm_asset"
    else
        regular install.sh
        regular "$asset"
    fi
    printf '%s  install.sh\n%s  %s\n' "${files[install.sh]}" "${files[$asset]}" "$asset" |
        cmp -s - SHA256SUMS || fail 'the two-line installer manifest is inconsistent'
)
