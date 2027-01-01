#!/usr/bin/env python3
"""Compile Common and Knowhere from upstream trees with a pinned CMake/Ninja graph."""

import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys

state = Path("/root/" + "n" * 81)
graphdoc = json.loads(
    (Path(__file__).resolve().parent / "graph.json").read_text().replace("@N@", str(state))
)
jobs = int(os.environ.get("JOBS", "4"))


def tasks(which):
    profile = graphdoc[which]
    return {
        obj: profile["rules"][rule] + ["-o", obj, "-c", source]
        for obj, rule, source in profile["units"]
    }


def build(job):
    obj, args = job
    path = Path(obj)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(obj + ".log", "w") as f:
        ret = sp.run(args, stdout=f, stderr=sp.STDOUT)
    if ret.returncode:
        if path.exists():
            path.unlink()
        raise RuntimeError(obj)
    print("PASS", path.name, flush=True)


if __name__ == "__main__":
    for which in sys.argv[1:] or ("milvus-common", "knowhere"):
        commands = tasks(which)
        rows = {}
        for obj, args in commands.items():
            source = Path(args[-1])
            k = str(source.relative_to(state / "cmake-inputs" / which))
            rows[k] = hashlib.sha256(source.read_bytes()).hexdigest()
        if rows != json.loads((Path(__file__).resolve().parent / (which + ".json")).read_text()):
            raise SystemExit("Source checksums differ")
        with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
            for future in pool.map(build, commands.items()):
                pass
