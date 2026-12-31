#!/usr/bin/env bash
# Only the cold default language tests need outbound HTTPS. Private network with
# no ingress ports forwarded, no access to the host's loopback, DNS via slirp.
set -euo pipefail
work=$(mktemp -d)
trap 'if [[ -n ${net:-} ]];then kill "$net" 2>/dev/null || :; wait "$net" || :;fi; rm -f "$work"/{ready,dns,slirp.log};rmdir "$work"' EXIT
echo nameserver 10.0.2.3 >"$work/dns"
unshare -Urnmpf --kill-child --mount-proc bash -ec '
    ip link set lo up
    mount --bind "$1/dns" /etc/resolv.conf
    for i in {1..400};do if [[ -s "$1/ready" ]];then shift;exec "$@";fi;sleep .05;done
    exit 2' _ "$work" "$@" &
pid=$!
for i in {1..200};do
  if [[ $(readlink "/proc/$pid/ns/net") != "$(readlink /proc/self/ns/net)" ]] && [[ -e "/proc/$pid/ns/net" ]];then break;fi
  sleep .02
done
slirp4netns --configure --mtu=65520 --disable-host-loopback --ready-fd=3 "$pid" tap0 3>"$work/ready" >"$work/slirp.log" 2>&1 &
net=$!
wait "$pid" || { cat "$work/slirp.log" >&2;exit 2; }
