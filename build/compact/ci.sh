#!/usr/bin/env bash
# From a clean checkout of the pinned commit. Never overwrite another build.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd -P)
[[ $# == 2 ]] || { echo 'Usage: bash ci.sh STOCK_DOWNLOAD_DIR OVERLAY.tar.gz' >&2; exit 2; }
[[ ! -e .cache && ! -L .cache && ! -e out && ! -L out ]] || { echo 'Need a fresh checkout' >&2; exit 2; }
sha256sum --strict -c --quiet "$here/SOURCE.sha256"
echo 'PASS pinned build source digests'
mkdir .cache
python3 -IBS "$here/compact.py" kit "$1" "$2" .cache/download
export MILVUS_LOCAL_NATIVE_SHA256=4ca98bebe086fe2f8e10121381a69f7cd28e2b5f6449d032b9ecb1cac431553d
export GOWORK=off GOTELEMETRY=off GOTOOLCHAIN=go1.26.12 UV_OFFLINE=1
# CGO linker action IDs vary with absolute paths even with -trimpath.
# Pass both release identifiers at link time, then verify the entire result.
python3 -IBS - "$here/lock.json" <<'ID'
from pathlib import Path
import json, sys
lock = json.load(open(sys.argv[1]))
old = Path('engine/build.sh').read_text()
marker = 'ldflags+=" -funcalign=1"'
if old.count(marker) != 1:
    raise SystemExit('Unknown engine build rules')
ids = ' -buildid=' + lock['go_build_id'] + ' -B 0x' + lock['gnu_build_id']
Path('.cache/engine-release.sh').write_text(old.replace(marker, marker[:-1] + ids + '"'))
ID
bash .cache/engine-release.sh
printf '%s  %s\n' 82b7f33c345c47a6e791f01dac73beea3127d8ee9cf03b2b8b5555feb91c598a .cache/engine-v2/milvus | sha256sum -c -
make package
python3 -IBS "$here/verify.py"
