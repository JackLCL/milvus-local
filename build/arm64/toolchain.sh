#!/usr/bin/env bash
# Use pinned packages as input data. Never invoke apt, dpkg installation or maintainer scripts.
set -euo pipefail
umask 077
root=$(cd "$(dirname "$0")" && pwd -P)
cache=$(realpath -e "$1")
for kind in cross target; do
    if [[ "$kind" = cross ]]; then
        base=https://archive.ubuntu.com/ubuntu
        digest=sha512sum
    else
        base=https://ports.ubuntu.com/ubuntu-ports
        digest=sha256sum
    fi
    while read -r path sha; do
        deb="$cache/${path##*/}"
        if [[ "${2:-}" == --fetch && ! -e "$deb" ]]; then
            curl -qfsSL --proto '=https' --proto-redir '=https' --retry 2 --max-time 180 -o "$deb.part" "$base/$path"
            printf '%s  %s\n' "$sha" "$deb.part" | "$digest" -c -
            mv "$deb.part" "$deb"
        fi
        printf '%s  %s\n' "$sha" "$deb" | "$digest" -c -
        if [[ "${2:-}" != --fetch ]]; then
            dpkg-deb -x "$deb" "$kind"
        fi
    done < "$root/$kind.lock"
done
if [[ "${2:-}" == --fetch ]]; then exit 0; fi
for item in cc:gcc-9 cxx:g++-9 strip:strip; do
    wrapper=${item%:*}
    tool=${item#*:}
    cat >"$wrapper" <<'SCRIPT'
#!/usr/bin/env bash
set -eu
tc="$(cd "$(dirname "$0")" && pwd)/cross"
export LD_LIBRARY_PATH="$tc/usr/lib/x86_64-linux-gnu"
SCRIPT
    if [[ "$wrapper" == strip ]]; then
        echo 'exec "$tc/usr/bin/aarch64-linux-gnu-strip" "$@"' >>"$wrapper"
    else
        printf 'exec "$tc/usr/bin/aarch64-linux-gnu-%s" --sysroot="$tc" "$@"\n' "$tool" >>"$wrapper"
    fi
    chmod +x "$wrapper"
done
