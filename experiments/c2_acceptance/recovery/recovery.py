"""Kill after an unflushed ACK, kill again on collection recovery, then verify all rows."""

import hashlib
import json
import os
import re
import signal
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

from pymilvus import MilvusClient

exe = Path(__file__).resolve().parents[3] / "out/milvus"
out = Path(sys.argv[1])
name = "doubleCrash"
n = 1024
r = dict(status="FAIL", inconclusive=False, explicit_flush=False, rows=n, dimension=32)


def run(td):
    assert __debug__ and os.getpid() == 1 and socket.if_nameindex() == [(1, "lo")]
    r["sha256"] = hashlib.sha256(exe.read_bytes()).hexdigest()
    assert (
        r["sha256"]
        == os.environ["C2_SHA"]
    )
    home = Path(td) / "instance"
    env = dict(
        HOME=td,
        TMPDIR=td,
        PATH="/usr/bin:/bin",
        MILVUS_LOCAL_HOME=str(home),
        OMP_NUM_THREADS="2",
        GOMAXPROCS="2",
    )

    def call(*args):
        p = sp.run(
            [exe, *args, "--json"],
            cwd=td,
            env=env,
            capture_output=True,
            timeout=125,
            check=True,
        )
        return json.loads(p.stdout)

    def owner(ready):
        info = json.loads((home / "run/process.json").read_text())
        pid = info["pid"]
        assert pid > 1 and info["ready"] is ready
        proc = Path("/proc") / str(pid)
        assert (proc / "cwd").resolve() == home / "data"
        assert b"MILVUS_LOCAL_OWNER=" + info["token"].encode() in (
            proc / "environ"
        ).read_bytes().split(b"\0")
        return pid

    rows = [
        dict(
            id=i,
            label=f"v{i}",
            vector=[((i * 37 + j * 143) % 2048) / 2048 for j in range(32)],
        )
        for i in range(1, n + 1)
    ]
    ids = list(range(1, n + 1))
    print("start")
    first = call()
    assert first["ready"]
    pid = owner(True)
    c = MilvusClient(uri=first["uri"], timeout=45)
    c.create_collection(name, dimension=32, consistency_level="Strong")
    cid = c.describe_collection(name).get("collection_id")
    r["collection_id"] = cid
    ack = c.insert(name, rows)
    now = time.monotonic()
    os.kill(pid, signal.SIGKILL)
    r["ack_to_kill_ms"] = round(1000 * (time.monotonic() - now), 4)
    assert os.waitpid(pid, 0)[1] == signal.SIGKILL
    c.close()
    r["ack"] = ack["insert_count"]
    assert r["ack"] == n and sorted(ack["ids"]) == ids
    print("ack", r)
    r.update(status="INCONCLUSIVE", inconclusive=True)
    log = home / "logs/milvus.log"
    offset = log.stat().st_size
    assert offset < 16 << 20
    with log.open("rb") as stream:
        stream.seek(offset)
        launcher = sp.Popen(
            [exe, "--json"], cwd=td, env=env, stdout=sp.PIPE, stderr=sp.PIPE
        )
        deadline = time.monotonic() + 100
        fragment = b""
        while launcher.poll() is None and time.monotonic() < deadline:
            fragment += stream.read()
            m = re.search(rb"collection on recovering\[collection=(\d+)\]", fragment)
            if m:
                second = owner(False)
                assert second != pid and str(cid) == m.group(1).decode()
                os.kill(second, signal.SIGKILL)
                r.update(
                    first_pid=pid,
                    second_pid=second,
                    ready_at_interrupt=False,
                    marker=m.group().decode(),
                    marker_offset=stream.tell() - len(fragment) + m.start(),
                    log_start=offset,
                )
                break
            fragment = fragment[-128:]
            time.sleep(0.003)
        else:
            r.update(
                status="INCONCLUSIVE",
                inconclusive=True,
                detail="No fresh recovery marker before readiness or timeout",
            )
            if launcher.poll() == 0:
                call("stop")
            return
    stdout, stderr = launcher.communicate(timeout=12)
    print("second", launcher.returncode, stdout[:100], stderr[:100])
    assert launcher.returncode != 0 and b"engine_exit" in stdout + stderr
    report = json.loads(stdout)
    assert report["ready"] is False and report["pid"] == second
    r.update(status="FAIL", inconclusive=False, engine_exit=True)
    final = call()
    assert final["ready"]
    r["final_pid"] = owner(True)
    c = MilvusClient(uri=final["uri"], timeout=45)
    r["count"] = c.query(
        name, filter="", output_fields=["count(*)"], consistency_level="Strong"
    )[0]["count(*)"]
    got = c.get(
        name,
        ids=ids,
        output_fields=["id", "label", "vector"],
        consistency_level="Strong",
    )
    assert len(got) == r["count"] == n
    for idx, (a, b) in enumerate(zip(rows, sorted(got, key=lambda x: x["id"]))):
        assert (
            a["id"] == b["id"]
            and a["label"] == b["label"]
            and a["vector"] == list(b["vector"])
        ), idx
    r["verified"] = n
    c.close()
    assert call("stop")["ready"] is False
    r.update(
        status="PASS",
        detail="All acknowledged IDs, strings and vectors match after SIGKILL during collection recovery",
    )


try:
    with tempfile.TemporaryDirectory(dir=out) as td:
        run(td)
except Exception as error:
    r["detail"] = type(error).__name__ + ": " + str(error)[:240]
    raise
finally:
    print(r)
    (out / "summary.json").write_text(json.dumps(r, indent=2) + "\n")
sys.exit(0 if r["status"] == "PASS" else 2)
