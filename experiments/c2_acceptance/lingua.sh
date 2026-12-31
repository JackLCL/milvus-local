#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
out=$(realpath -m "$1")
mkdir -p "$out"
cd "$L"
export TMPDIR="$out"
test ! -f "$out/mirror.log"
unshare -Urnpf --kill-child --mount-proc bash -ec 'ip link set lo up;exec "$@"' _ "$V" -Bu tests/lingua.py --candidate "$C2_BINARY" --model "$L/out/compact-v2/lingua-3.0.8-amd64.bin" >"$out/mirror.log" 2>&1
"$V" -BS - "$out" <<'PY'
from pathlib import Path
import json,os,sys
folder=Path(sys.argv[1])
log=(folder/'mirror.log').read_text()
keys=['Start, default and explicit Whatlang without a download PASS',
      'truncated rejected, service still alive, no cache published PASS',
      'corrupt rejected, service still alive, no cache published PASS',
      'Concurrent first use fetched one verified 93229056 byte model',
      'Lingua string and object token equivalence PASS',
      'Offline reopen without another request PASS',
      'Damaged cache replaced after verified re-download, data and tokens intact PASS']
assert all(k in log for k in keys)
(folder/'summary.json').write_text(json.dumps(dict(engine=os.environ['C2_SHA'], checks=keys),indent=2)+'\n')
PY
