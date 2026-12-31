#!/usr/bin/env bash
source "$(dirname "$0")/env.sh"
test -f "$L/tests/sdk/run.sh" || { echo "Missing restart SDK runner" >&2; exit 2; }
export C2_PROFILE=${C2_PROFILE:-core}
[[ $C2_PROFILE == core || $C2_PROFILE == full ]]
o=$(realpath -m "$1")
mkdir -p "$o" "$L/.cache/accept"
id=ca$(date +%s)$$
work=$(mktemp -d "$L/.cache/accept/guards.XXXXXXXX")
echo "Private fixture: $work"
fixture=$("$V" -BS "$A/stage_assets.py" stage "$work")
cd "$fixture"
migration(){
  bash "$fixture/../migration/replay.sh" "$C2_BINARY" "$id" >"$o/migration.log" 2>&1
  cp "$fixture/../migration/$id.jsonl" "$o/migration.jsonl"
}
crash(){
  "$V" -B "$A/field_reference.py" "$o/compose-fields.json" >"$o/compose-fields.log" 2>&1 || { tail -10 "$o/compose-fields.log" >&2; return 1; }
  cp "$o/compose-fields.json" "$fixture/compose-fields.json"
  STRICT=1 bash check.sh qa qa "$id" >"$o/restart.log" 2>&1
  cp "cases/$id/events.jsonl" "$o/restart.jsonl"
  grep -q '"complete": true' "$o/restart.jsonl"
}
limit(){
  local t=$1 tag="$1$id"
  shift
  (cd "$fixture/capacity"
   bash "$t"_trial "$tag" "$@" || { tail -10 "runs/$tag.log" >&2; exit 1; }
   cp "runs/$tag/events.jsonl" "$o/$t.jsonl"
   cp "runs/$tag/resource.jsonl" "$o/$t-resource.jsonl")
}
migration || { tail -15 "$o/migration.log" >&2; exit 1; }
crash & b=$!
rc=0
wait "$b" || rc=1
if [[ $C2_PROFILE == full ]]; then
  # Each 1 GiB ext4 volume is a private file. Run one at a time so the
  # drives need only two distinct allowed CPU IDs and one loop device.
  read -r server client < <("$V" -BS -c 'import os; a,b,*_=sorted(os.sched_getaffinity(0)); print(a,b)')
  limit cert "$server" "$client" 384 flat 40000
  limit ack "$server" "$client" 384 ack 14000
  limit fault "$server" "$client" 384 fault 20000
fi
((rc == 0)) || exit "$rc"
"$V" -BS "$A/stage_assets.py" audit "$o"
cd "$L"
"$V" -BS "$A/stage_assets.py" cleanup "$work"
