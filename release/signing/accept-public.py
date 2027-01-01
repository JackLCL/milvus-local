#!/usr/bin/env python3
"""Capture real Linux x86-64 public_install evidence from a trusted checkout."""

import ctypes
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
URL = "https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3/install.sh"
COL = "public_installer_acceptance"
ROWS = [
    dict(id=1, vector=[1.0, 0.0, 0.0, 0.0], label="first"),
    dict(id=2, vector=[0.0, 1.0, 0.0, 0.0], label="second"),
    dict(id=3, vector=[0.0, 0.0, 1.0, 0.0], label="third"),
]


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(file):
    h = hashlib.sha256()
    with file.open("rb") as src:
        for block in iter(lambda: src.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def children():
    ids = Path(f"/proc/self/task/{os.getpid()}/children").read_text()
    return [int(pid) for pid in ids.split()]


def exercise(home, commit, log):
    require(not list(home.iterdir()), "need an empty home")
    require(ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0, "could not become subreaper")
    require(not children(), "use a dedicated process")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        HOME=str(home), PATH=os.environ["PATH"], TMPDIR=str(home), MILVUS_LOCAL_PORT=str(port)
    )
    exe = home / ".local/bin/milvus"

    def record(event, **data):
        log.write(
            json.dumps(
                dict(utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), event=event, **data),
                sort_keys=True,
            )
            + "\n"
        )
        log.flush()

    def call(action):
        args = (
            ["bash", HERE / "install-strict.sh", commit, "--json"]
            if action == "install"
            else [exe, action, "--json"]
        )
        since = time.monotonic()
        p = subprocess.run(
            args,
            cwd=home,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            timeout=3400 if action == "install" else 180,
        )
        require(p.returncode == 0, f"{action} failed ({p.returncode}) {p.stderr[-500:]}")
        reply = json.loads(p.stdout)
        require(
            reply.get("version") == "3.0.8"
            and reply.get("local_version") == "3.0.8-local.3"
            and reply.get("platform") == "linux/amd64",
            "unexpected binary version",
        )
        if action == "install":
            m = re.findall(r"^Verified package SHA256: ([0-9a-f]{64})$", p.stderr, re.M)
            a = re.findall(
                r"^Verified release v3\.0\.8-local\.3, commit ([0-9a-f]{40}), manifest "
                r"([0-9a-f]{64}), scope runtime\.$",
                p.stderr,
                re.M,
            )
            require(len(m) == len(a) == 1 and a[0][0] == commit, "missing verification report")
            reply["package_sha256"] = m[0]
            reply["manifest_sha256"] = a[0][1]
            record("verified_install", commit=commit, url=URL, manifest=a[0][1], package=m[0])
        record(
            "command",
            action=action,
            status=reply.get("status"),
            pid=reply.get("pid"),
            exit=p.returncode,
            seconds=round(time.monotonic() - since, 3),
        )
        return reply

    def ready(reply):
        pid = reply["pid"]
        require(
            reply["ready"] is True
            and reply["uri"] == f"http://127.0.0.1:{port}"
            and reply["data"] == str(home / ".milvus/data"),
            "unexpected endpoint",
        )
        require(
            pid > 1
            and children() == [pid]
            and b"/@milvus/bin/milvus" in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0"),
            "expected one service",
        )
        return pid

    def rest(route, **kwargs):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        try:
            if route != "collections/list":
                kwargs["collectionName"] = COL
            conn.request(
                "POST",
                "/v2/vectordb/" + route,
                json.dumps(kwargs),
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            obj = json.loads(response.read())
            record("rest", route=route, http=response.status, code=obj.get("code"))
            require(response.status == 200 and obj["code"] == 0, f"failed {route}")
            return obj.get("data")
        finally:
            conn.close()

    def readback(stage):
        result = rest(
            "entities/query",
            filter="id >= 0",
            outputFields=["id", "label", "vector"],
            consistencyLevel="Strong",
        )
        rows = sorted(
            [
                dict(id=int(r["id"]), vector=list(map(float, r["vector"])), label=r["label"])
                for r in result
            ],
            key=lambda r: r["id"],
        )
        require(rows == ROWS, "dataset changed")
        hits = rest(
            "entities/search",
            data=[ROWS[0]["vector"]],
            limit=1,
            outputFields=["label"],
            consistencyLevel="Strong",
        )
        require(
            len(hits) == 1 and int(hits[0]["id"]) == 1 and hits[0]["label"] == "first",
            "bad top hit",
        )
        sha = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        record("readback", stage=stage, rows=len(rows), top1=1, sha256=sha)
        return sha

    def stop(pid):
        require(call("stop")["status"] == "stopped", "stop failed")
        require(os.waitpid(pid, 0) == (pid, 0) and not children(), "service still running")
        require(call("status")["status"] == "stopped", "bad final status")

    runs = []
    try:
        for stage in ("fresh", "repeat"):
            reply = call("install")
            pid = ready(reply)
            require(ready(call("status")) == pid, "status mismatch")
            if not runs:
                inode = exe.stat().st_ino
                require(rest("collections/list") == [], "nonempty instance")
                rest(
                    "collections/create",
                    dimension=4,
                    autoID=False,
                    metricType="COSINE",
                    consistencyLevel="Strong",
                )
                require(
                    rest("entities/insert", data=ROWS)["insertCount"] == len(ROWS), "insert failed"
                )
            else:
                require(
                    pid == runs[0]["pid"] and exe.stat().st_ino == inode,
                    "installer replaced process",
                )
            run = dict(
                stage=stage,
                url=URL,
                package_sha256=reply["package_sha256"],
                manifest_sha256=reply["manifest_sha256"],
                binary_sha256=digest(exe),
                signature_verified=True,
                no_prompt=True,
                ready=True,
                status_json=True,
                search_verified=True,
                commands=1,
                service_processes=len(children()),
                exit=0,
                pid=pid,
                dataset_sha256=readback(stage),
                downloaded=True,
            )
            require(
                all(run[k] == runs[0][k] for k in run if k != "stage") if runs else True,
                "repeat changed release or data",
            )
            runs.append(run)
        stop(pid)
        restarted = ready(call("start"))
        require(restarted != pid and ready(call("status")) == restarted, "restart failed")
        rest("collections/load")
        require(readback("restart") == runs[0]["dataset_sha256"], "restart lost data")
        stop(restarted)
        runs[0]["empty_home"] = True
        runs[1].update(clean_stop=True, restart_verified=True)
        return runs
    finally:
        # Only descendants of this check can be owned by its isolated instance.
        if children() and exe.is_file():
            subprocess.run(
                [exe, "stop", "--json"], env=env, cwd=home, capture_output=True, timeout=90
            )
            for child in children():
                os.waitpid(child, os.WNOHANG)


def main():
    if len(sys.argv) != 3 or not re.fullmatch("[0-9a-f]{40}", sys.argv[1]):
        raise SystemExit("usage: accept-public.py TRUSTED_COMMIT OUTPUT_DIR")
    os.umask(0o077)
    out = Path(sys.argv[2]) / "external"
    out.mkdir(parents=True, exist_ok=True)
    require(not out.is_symlink(), "use a real directory")
    report = out / "public_install.json"
    require(not report.exists(), "use a fresh output directory")
    log = out / "public_install.log"
    with log.open("x", encoding="utf8") as stream, tempfile.TemporaryDirectory() as tmp:
        runs = exercise(Path(tmp), sys.argv[1], stream)
    data = dict(
        schema=1,
        engine_sha256=runs[0]["binary_sha256"],
        runs=runs,
        log_sha256=digest(log),
        release_commit=sys.argv[1],
    )
    with report.open("x", encoding="utf8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    print(report)


if __name__ == "__main__":
    main()
