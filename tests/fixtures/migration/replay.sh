#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
here=$(realpath "$(dirname "$0")")
exe=$(realpath -e "${1:-$here/../../../out/milvus}")
label=${2:-recheck-$(date +%Y%m%d-%H%M%S)}
[[ $label =~ ^[a-zA-Z0-9_-]+$ && -x $exe && -f $(dirname "$exe")/manifest.json && ! -e "$here/$label.jsonl" ]]
wd=$(mktemp -d "$here/run-XXXXXXXX")
echo "Private test case: $(basename "$wd")"
cleanup() {
  rc=$?
  if [[ -f "$wd/active-project" ]];then
    printf '%s\n' "Project may remain. Check private active-project marker." >&2
  else
    if [[ $rc != 0 && -f "$wd/stage" ]];then echo "Failed stage: $(<"$wd/stage")" >&2;fi
    python3 -ISB "$here/private_cleanup.py" "$wd"
  fi
}
trap cleanup EXIT
bash "$here/seed.sh" "$exe" "$wd" >"$wd/private.log" 2>&1
echo 'Both backups verified, private Local and S3 stopped.'
bash "$here/restore.sh" "$wd" >"$wd/restore.log" 2>&1
python3 -ISB "$here/audit.py" "$wd/events.jsonl"
cp -n "$wd/events.jsonl" "$here/$label.jsonl"
