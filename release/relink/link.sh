#!/usr/bin/env bash
# Run in an unprivileged namespace, separate from the build directory.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
inputs=$(realpath "$1")
toolchain=$(realpath "$2")
work=$(realpath -m "$3")
variant=${4:-orig}
[[ $variant == orig || $variant == changed ]]
(cd "$inputs" && sha256sum --quiet --check "$here/input-files.sha256")
mkdir -m700 "$work"
root=(--ro-bind /usr /usr --ro-bind /bin /bin --ro-bind /lib /lib --ro-bind /lib64 /lib64)
if [[ -n ${RELINK_SYSROOT:-} ]]; then
  test -x "$RELINK_SYSROOT/usr/bin/strip"
  root=(--ro-bind "$RELINK_SYSROOT/usr" /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64)
fi
for kind in storage core; do
  env -i PATH=/usr/bin:/bin LC_ALL=C bwrap --die-with-parent --unshare-net \
    "${root[@]}" \
    --ro-bind "$inputs" /inputs --ro-bind "$toolchain" /toolchain \
    --ro-bind "$here/runlink.py" /link.py --bind "$work" /work --tmpfs /tmp \
    --dev /dev --proc /proc --chdir /work --setenv HOME /tmp --setenv LIBRARY_PATH /inputs/extras \
    /usr/bin/python3 -IBS /link.py "$kind" "$variant"
  (cd "$work" && sha256sum "$kind.so")
done
