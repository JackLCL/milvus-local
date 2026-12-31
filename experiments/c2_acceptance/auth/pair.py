"""Independent, disposable authentication and authorization probe."""

import hashlib
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "admin"))
import check as admin  # noqa: E402

if not __debug__:
    raise RuntimeError("Requires assertions")
logging.disable(logging.CRITICAL)
targets = admin.targets
B = admin.BINARY


def rest(uri, user="", pw="", route="collections/list", body=None):
    url = urlsplit(uri)
    assert url.hostname == "127.0.0.1"
    connection = HTTPConnection("127.0.0.1", url.port, timeout=3)
    try:
        headers = {"Content-Type": "application/json"}
        if user:
            headers["Authorization"] = f"Bearer {user}:{pw}"
        connection.request(
            "POST", "/v2/vectordb/" + route, json.dumps(body or {}), headers
        )
        res = connection.getresponse()
        return res.status, json.loads(res.read())
    finally:
        connection.close()


@contextmanager
def local(folder, pw, cli):
    assert os.getpid() == 1 and [i[1] for i in socket.if_nameindex()] == ["lo"]
    with B.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == admin.ENGINE
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        base = dict(
            HOME=tmp,
            TMPDIR=tmp,
            PATH="/usr/bin:/bin",
            OMP_NUM_THREADS="2",
            GOMAXPROCS="2",
        )
        root = Path(tmp) / ".milvus"

        def run(*args, env=base):
            return subprocess.run(
                [B, *args, "--json"],
                cwd=tmp,
                env=env,
                text=True,
                capture_output=True,
                timeout=115,
            )

        assert run("status").returncode == 0
        cfg = root / "current/configs/user.yaml"
        assert cfg.resolve().is_relative_to(root)
        assert not cfg.exists() or not cfg.read_text().strip()
        cfg.write_text(
            f'common:\n  security:\n    authorizationEnabled: true\n    defaultRootPassword: "{pw}"\n'
        )
        t = time.monotonic()
        child = subprocess.Popen(
            [B, "--json"],
            cwd=tmp,
            env=base,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            uri = "http://127.0.0.1:19530"
            for _ in range(180):
                try:
                    status, res = rest(uri, "root", pw)
                    if status == 200 and res.get("code") == 0 and res.get("data") == []:
                        break
                except OSError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError("root cannot access authenticated Local")
            cli["root_ready_s"] = round(time.monotonic() - t, 3)
            print("user.yaml root online", cli, flush=True)
            yield uri
            stdout, stderr = child.communicate(timeout=115)
            cli["elapsed_s"] = round(time.monotonic() - t, 3)
            print(
                "CLI code",
                child.returncode,
                "len",
                len(stdout),
                len(stderr),
                flush=True,
            )
            summary = json.loads(stdout or stderr)
            cli["start"] = {
                "exit": child.returncode,
                **{
                    k: v
                    for k, v in summary.items()
                    if k in ("code", "status", "error_code", "ready", "ok")
                },
            }
            if "collections/list" in stdout + stderr:
                cli["start"]["probe"] = "collections/list"
            status = run("status")
            cli["status"] = {
                k: v
                for k, v in json.loads(status.stdout).items()
                if k in ("status", "ready", "ok", "version")
            }
            from probe_log import aggregate

            aggregate(root / "logs/milvus.log", folder / "http_codes.json")
            print("cli", cli, flush=True)
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)
            cli["stop_exit"] = run("stop").returncode
        with tempfile.TemporaryDirectory(dir=folder) as other:
            env = dict(
                base,
                HOME=other,
                TMPDIR=other,
                COMMON_SECURITY_AUTHORIZATIONENABLED="true",
                COMMON_SECURITY_DEFAULTROOTPASSWORD=pw,
            )
            try:
                start = run(env=env)
                status, res = rest(uri)
                authenticated, response = rest(uri, "root", pw)
                original = json.loads(start.stdout)
                status_reply = json.loads(run("status",env=env).stdout)
                repeated = json.loads(run(env=env).stdout)
                assert original["pid"] == repeated["pid"] == status_reply["pid"]
                assert all(r["ready"] for r in (original, repeated, status_reply))
                assert pw not in start.stdout + start.stderr and pw not in (
                    Path(other) / ".milvus/data/instance.json").read_text()
                restart = run("restart",env=dict(base, HOME=other, TMPDIR=other))
                reopened = json.loads(restart.stdout)
                assert reopened["ready"] and reopened["pid"] != original["pid"]
                denied, denial = rest(uri)
                granted, check = rest(uri,"root",pw)
                cli["env_override"] = {
                    "authenticated": [authenticated,response.get("code")],
                    "same_pid": True,
                    "restart_anonymous": [denied,denial.get("code")],
                    "restart_root": [granted,check.get("code")],
                    "start_exit": start.returncode,
                    "anonymous_status": status,
                    "anonymous_code": res.get("code"),
                }
            finally:
                run("stop", env=env)


@contextmanager
def compose(pw):
    base = targets.services

    def services(k, s):
        entry, spec = base(k, s)
        spec[entry]["environment"].update(
            COMMON_SECURITY_AUTHORIZATIONENABLED="true",
            COMMON_SECURITY_DEFAULTROOTPASSWORD=pw,
        )
        return entry, spec

    def authorized(uri, operation, **kwargs):
        assert operation == "collections/list"
        status, res = rest(uri, "root", pw)
        if status != 200 or res.get("code") != 0:
            raise RuntimeError("compose not ready")
        return res["data"]

    with (
        patch.object(targets, "services", services),
        patch.object(targets, "post", authorized),
        admin.private_compose() as (uri, _),
    ):
        yield uri


if __name__ == "__main__":
    mode = sys.argv[1]
    folder = Path(sys.argv[2])
    assert folder.name.startswith("run-")
    if mode == "compare":
        from scenarios import compare

        compare(folder)
    else:
        assert mode in ("local", "compose")
        pw = "X2" + secrets.token_hex(10)
        cli = {}
        with local(folder, pw, cli) if mode == "local" else compose(pw) as uri:
            from scenarios import exercise

            result = exercise(uri, pw, rest, folder, mode)
        result["cli"] = cli
        (folder / (mode + ".json")).write_text(json.dumps(result, indent=2))
