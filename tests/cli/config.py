"""Run the packaged CLI and check configuration against a live Milvus server."""

import json
import socket
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path


def test_config(binary, home):
    env = {"HOME": str(home), "TMPDIR": str(home), "PATH": "/usr/bin:/bin"}

    def cli(*args, error=None):
        result = subprocess.run(
            [binary, *args, "--json"], cwd=home, env=env, text=True,
            capture_output=True, timeout=120,
        )
        reply = json.loads(result.stdout)
        if error:
            assert result.returncode and reply.get("code") == error, reply
        else:
            assert result.returncode == 0, (reply, result.stderr)
        return reply

    def expect_line(expected, *args):
        result = subprocess.run(
            [binary, *args], cwd=home, env=env, capture_output=True, timeout=120,
        )
        assert result.returncode == 0 and not result.stderr, result
        assert result.stdout == (expected + "\n").encode(), result

    def create(name, dimension):
        req = urllib.request.Request(
            uri + "/v2/vectordb/collections/create",
            data=json.dumps({"collectionName": name, "dimension": dimension}).encode(),
            headers={"Content-Type": "application/json"},
        )
        client = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with client.open(req, timeout=20) as response:
            return json.load(response)

    root = home / ".milvus"
    root.mkdir(mode=0o700)
    config = root / "config.yaml"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config.write_text(f"proxy:\n  port: {port}\n  maxDimension: 4\n")
    cli("config", "validate")
    try:
        cli("up", error="usage")
        assert cli("status")["status"] == "stopped"
        expect_line("Milvus is stopped.", "status")
        ready = f"✓ Milvus is ready at http://127.0.0.1:{port}"
        expect_line(ready)
        server = cli()
        assert {"status", "ready", "uri", "pid", "version", "local_version",
                "platform", "data", "log", "cli"} <= server.keys(), server
        expect_line(ready, "start")
        expect_line(ready, "status")
        assert cli("status") == server
        cli("down", error="usage")
        for command in ("backup", "restore", "migrate"):
            cli(command, error="usage")
            cli(command, "--help", error="usage")
        assert not (root / "tools").exists()
        assert cli("status")["pid"] == server["pid"]
        assert cli("start")["pid"] == server["pid"]
        uri = server["uri"]
        assert server["ready"] and uri == f"http://127.0.0.1:{port}"
        assert create("first", 4)["code"] == 0
        rejected = create("too_large", 8)
        assert rejected["code"] != 0 and "dimension" in rejected["message"].lower()

        key = "proxy.maxDimension"
        cli("config", "set", key, "16")
        assert cli("config", "show")["config"][key] == 16
        assert cli("config", "show", "--active")["config"][key] == 4

        custom = home / "one-shot.yaml"
        custom.write_text("proxy: [\n")
        cli("restart", "--config", custom, error="invalid_config")
        assert cli("status")["pid"] == server["pid"]
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            custom.write_text(f"proxy:\n  port: {busy.getsockname()[1]}\n")
            cli("restart", "--config", custom, error="port_unavailable")
            assert cli("status")["pid"] == server["pid"]

        custom.write_text(f"proxy:\n  port: {port}\n  maxDimension: 8\n")
        assert cli("restart", "--config", custom)["ready"]
        assert cli("config", "show", "--active")["config"][key] == 8
        assert create("larger", 8)["code"] == 0
        expect_line(ready, "restart")
        assert cli("status")["ready"]
        assert cli("config", "show", "--active")["config"][key] == 16
        assert create("largest", 16)["code"] == 0
        cli("stop")
        assert cli("start", "--config", custom)["ready"]
        assert cli("config", "show", "--active")["config"][key] == 8
        expect_line("Milvus is stopped.", "stop")
        expect_line("Milvus is stopped.", "status")
        saved = config.read_bytes()
        backup = Path(cli("config", "reset")["backup"])
        assert backup.read_bytes() == saved and not config.exists()
    finally:
        cli("stop")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__:
        sys.exit("Usage: python3 -IBS tests/cli/config.py /path/to/milvus")
    executable = Path(sys.argv[1]).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="milvus-config-") as tmp:
        test_config(executable, Path(tmp))
    print("PASS CLI lifecycle, native YAML, restart preflight, active settings and reset")
