"""Fail closed on absent cases, unverified common failures and behavioral differences."""

import collections
import csv
import json
import os
import sys
from pathlib import Path

if not __debug__:
    raise RuntimeError("Assertions must be enabled")
plan = json.loads(Path(__file__).with_name("cases.json").read_text())
out = Path(sys.argv[1])
groups = sys.argv[2:] or ["core", "extra", "advanced"]


def read(group, side):
    es = [
        json.loads(line)
        for line in (out / f"{group}.{side}.jsonl").read_text().splitlines()
    ]
    assert es[-1]["complete"] and es[0]["side"] == side and es[0]["group"] == group
    assert any(e.get("version") == "3.0.8" for e in es)
    cases = {e["case"]: e for e in es if "case" in e}
    assert len(cases) == sum("case" in e for e in es) > 0
    return es[0], cases


def match(a, b):
    if not a or not b:
        return "missing"
    if a["status"] == b["status"] == "pass":
        return "same" if a["result"] == b["result"] else "different"
    if a["status"] == "pass":
        return "compose_failed"
    if b["status"] == "pass":
        return "local_failed"
    return "both_failed"


summary = dict(version="3.0.8", groups=groups, metadata={}, cases=[])
rpcs = {k: set() for k in ("local", "compose")}
for group in groups:
    a, x = read(group, "local")
    b, y = read(group, "compose")
    assert a["driver"] == b["driver"] == "3.0.7"
    assert (
        a["artifact"]
        == (os.getenv("C2_SHA") or json.loads((out.parent / "identity.json").read_text())["engine"])
    )
    assert (
        b["artifact"]
        == "sha256:ac984671b9c46e84b401971706fea9dd5b14876faffe5606fb7d1bc6a472cb98"
    )
    summary["metadata"][group] = dict(local=a, compose=b)
    for name in sorted(set(x) | set(y) | set(plan[group])):
        local_row = x.get(name)
        compose_row = y.get(name)
        result = match(local_row, compose_row) if name in plan[group] else "unplanned"
        for target, record in (("local", local_row), ("compose", compose_row)):
            if record:
                rpcs[target].update(record["rpc"])
        summary["cases"].append(
            dict(
                group=group,
                name=name,
                status=result,
                local=local_row,
                compose=compose_row,
            )
        )
        if result != "same":
            print(
                result,
                name,
                (local_row or {}).get("code"),
                (compose_row or {}).get("code"),
            )
names = [k["name"] for k in summary["cases"]]
assert len(set(names)) == len(names)
summary["counts"] = dict(collections.Counter(e["status"] for e in summary["cases"]))
summary["rpc"] = {k: sorted(v) for k, v in rpcs.items()}
summary["pass"] = len(summary["cases"]) == summary["counts"].get("same", 0)
(out / "results.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2) + "\n"
)


def normalized(rec):
    if not rec:
        return None
    return {k: v for k, v in rec.items() if k in ("result", "status", "kind", "code")}


for side in ("local", "compose"):
    side_data = {d["name"]: normalized(d[side]) for d in summary["cases"]}
    (out / (side + ".json")).write_text(
        json.dumps(side_data, ensure_ascii=False, indent=2) + "\n"
    )
different = {
    d["name"]: {k: normalized(d[k]) for k in ("local", "compose")}
    for d in summary["cases"]
    if d["status"] != "same"
}
(out / "diff.json").write_text(
    json.dumps(different, ensure_ascii=False, indent=2) + "\n"
)
with (out / "matrix.csv").open("w", encoding="utf-8-sig", newline="") as stream:
    w = csv.writer(stream)
    w.writerow(
        [
            "Group",
            "Case",
            "Comparison",
            "Local assertion",
            "Standalone assertion",
            "Local error code",
            "Standalone error code",
            "Local time (s)",
            "Standalone time (s)",
            "Local RPCs",
            "Standalone RPCs",
        ]
    )
    for row in summary["cases"]:
        left, right = row["local"] or {}, row["compose"] or {}
        w.writerow(
            [
                row["group"],
                row["name"],
                row["status"],
                left.get("status"),
                right.get("status"),
                left.get("code"),
                right.get("code"),
                left.get("seconds"),
                right.get("seconds"),
                " ".join(left.get("rpc", [])),
                " ".join(right.get("rpc", [])),
            ]
        )
print(summary["counts"], {k: len(v) for k, v in rpcs.items()})
sys.exit(0 if summary["pass"] else 2)
