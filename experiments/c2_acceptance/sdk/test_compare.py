"""Exercise fail-closed SDK comparison offline using a copy of a successful report."""

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if not __debug__:
    raise RuntimeError("Python assertions are required")

HERE = Path(__file__).resolve().parent
reference = Path(sys.argv[1]).resolve()
baseline = [
    json.loads((reference / f"{side}.json").read_text())
    for side in ("local", "compose")
]


def probe(work, mutation):
    data = copy.deepcopy(baseline)
    go = [side["clients"]["go"] for side in data]
    if mutation == "missing":
        del go[0]["checks"]["get"]
    elif mutation == "both_unexpected":
        for client in go:
            client["checks"]["get"] = []
    elif mutation == "different":
        go[1]["checks"]["get"] = ["22:other"]
    elif mutation == "exit":
        go[0]["exit"] = 1
    elif mutation == "leftover":
        data[1]["leftover"] = ["unexpected"]
    for label, inputs in zip(("local", "compose"), data):
        (work / f"{label}.json").write_text(json.dumps(inputs))
    p = subprocess.run(
        [sys.executable, "-B", HERE / "driver.py", "compare", work],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert p.returncode == (0 if mutation == "pass" else 1), p.stderr
    results = json.loads((work / "result.json").read_text())
    assert results["ok"] == (mutation == "pass")
    if mutation not in ("exit", "leftover"):
        assert results["clients"]["go"]["cases"]["get"]["result"] == mutation
    print(mutation, "OK")


with tempfile.TemporaryDirectory(dir=reference.parent) as d:
    for mode in ("pass", "different", "both_unexpected", "missing", "exit", "leftover"):
        probe(Path(d), mode)
