"""Exercise the generated installer with a fresh user home and private loopback mirrors."""

from contextlib import contextmanager
import ctypes
import hashlib
import http.server
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
import urllib.request

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "out"
INSTALL = OUT / "install.sh"
RELEASE = json.loads((OUT / "release.json").read_text())
PACKAGE = OUT / RELEASE["asset"]


def execute(env, args, error=None):
    result = subprocess.run(
        args, env=env, cwd=env["HOME"], capture_output=True, text=True, timeout=180
    )
    assert (result.returncode != 0) == bool(error), (args, result.stdout, result.stderr)
    response = json.loads(result.stdout)
    if error:
        assert response["status"] == "error" and response["code"] == error, response
    return response


def local(*args):
    return ["bash", str(INSTALL), "--json", *args]


class Mirror(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path == "/release/install.sh":
            script = self.server.script
            self.send_response(200)
            self.send_header("Content-Length", str(len(script)))
            self.end_headers()
            self.wfile.write(script)
        elif self.path in (f"/release/{PACKAGE.name}", f"/corrupt/{PACKAGE.name}"):
            self.send_response(200)
            self.send_header("Content-Length", str(PACKAGE.stat().st_size))
            self.end_headers()
            with PACKAGE.open("rb") as f:
                if self.path.startswith("/corrupt"):
                    self.wfile.write(bytes([f.read(1)[0] ^ 1]))
                shutil.copyfileobj(f, self.wfile, 1024 * 1024)
        else:
            self.send_error(404)


@contextmanager
def mirror(env, tls):
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Mirror) as server:
        server.requests = []
        server.script = INSTALL.read_bytes()
        scheme = "https" if tls else "http"
        server.url = f"{scheme}://127.0.0.1:{server.server_port}/release"
        if tls:
            cert = Path(env["HOME"]) / "cert.pem"
            key = cert.with_name("key.pem")
            subprocess.run(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:2048",
                    "-nodes",
                    "-days",
                    "1",
                    "-subj",
                    "/CN=127.0.0.1",
                    "-addext",
                    "subjectAltName=IP:127.0.0.1",
                    "-keyout",
                    key,
                    "-out",
                    cert,
                ],
                env=env,
                cwd=env["HOME"],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=30,
            )
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert, key)
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
            env["CURL_CA_BUNDLE"] = str(cert)
            # Render in memory to test a piped HTTPS install without --source.
            spec = importlib.util.spec_from_file_location(
                "generate", HERE / "generate.py"
            )
            generator = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(generator)
            server.script = generator.render(server.url).encode()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def isolated():
    with tempfile.TemporaryDirectory(prefix=".check-", dir=HERE) as tmp:
        home = Path(tmp) / "isolated user"
        home.mkdir()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        env = dict(
            HOME=str(home), TMPDIR=tmp, PATH=os.defpath, MILVUS_LOCAL_PORT=str(port)
        )
        yield env, home / ".local/bin/milvus"


def negatives():
    with isolated() as (env, exe):
        execute(env, local("--source"), "usage")
        for src in (
            "http://example.invalid",
            "http://127.0.0.1@invalid",
            "file:///tmp",
            "https://user@invalid",
        ):
            execute(env, local("--source", src), "source")
        with mirror(env, False) as srv:
            execute(
                env,
                local("--source", srv.url.replace("/release", "/corrupt")),
                "checksum",
            )
            execute(env, local("--source", srv.url + "/missing"), "download")
        assert not exe.exists() and not list(exe.parent.iterdir())
        victim = Path(env["HOME"]) / "keep"
        victim.write_text("unchanged")
        for kind in ("different", "symlink", "hardlink"):
            if kind == "symlink":
                exe.symlink_to(victim)
            elif kind == "hardlink":
                os.link(victim, exe)
            else:
                exe.write_text("unchanged")
                exe.chmod(0o700)
            before = exe.lstat()
            execute(env, local(), "conflict")
            assert (
                exe.lstat().st_ino == before.st_ino
                and exe.read_text() == victim.read_text() == "unchanged"
            )
            exe.unlink()
        exe.parent.rmdir()
        exe.parent.symlink_to(Path(env["HOME"]), target_is_directory=True)
        execute(env, local(), "home")
        assert not (Path(env["HOME"]) / "milvus").exists()
        assert not (Path(env["HOME"]) / ".milvus").exists()
    print(
        "PASS invalid sources, corrupt package, download errors, conflicting files and links",
        flush=True,
    )


def exercise(env, exe, method, command):
    pid = None
    try:
        start = time.perf_counter()
        result = execute(env, command)
        first = time.perf_counter() - start
        pid = result["pid"]
        uri = "http://127.0.0.1:" + env["MILVUS_LOCAL_PORT"]
        assert result["ready"] and result["uri"] == uri and result["cli"] == str(exe)
        info = execute(env, [exe, "version", "--json"])
        for key in ("version", "local_version", "platform"):
            assert info[key] == result[key] == RELEASE[key]
        assert PACKAGE.name == f"milvus-local-v{info['local_version']}-linux-amd64.run"
        assert result["data"] == str(Path(env["HOME"]) / ".milvus/data")
        assert exe.stat().st_mode & 0o7777 == 0o700 and list(exe.parent.iterdir()) == [
            exe
        ]
        digest = hashlib.sha256()
        with exe.open("rb") as f:
            for buf in iter(lambda: f.read(1024 * 1024), b""):
                digest.update(buf)
        assert (
            digest.hexdigest()
            == json.loads((OUT / "manifest.json").read_text())["sha256"]
        )
        before = exe.stat()
        repeated = execute(env, local("--source", str(exe.parent / "missing")))
        after = exe.stat()
        assert before.st_ino == after.st_ino and before.st_ctime_ns == after.st_ctime_ns
        status = execute(env, [exe, "status", "--json"])
        assert (
            status["ready"]
            and repeated["ready"]
            and status["pid"] == repeated["pid"] == pid
        )
        request = urllib.request.Request(
            uri + "/v2/vectordb/collections/list",
            b"{}",
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            request, timeout=15
        ) as res:
            reply = json.load(res)
        assert reply["code"] == 0 and reply["data"] == []
    finally:
        if exe.is_file():
            assert execute(env, [exe, "stop", "--json"])["status"] == "stopped"
            if pid is not None:
                assert os.waitpid(pid, 0) == (pid, 0)
            assert execute(env, [exe, "status", "--json"])["status"] == "stopped"
    print(
        f"PASS {method}, first ready in {first:.3f}s, repeat, CLI, REST, stop",
        flush=True,
    )


def main():
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    os.umask(0o077)
    assert (
        ctypes.CDLL(None).prctl(36, 1, 0, 0, 0) == 0
    )  # Reap and check the detached service.
    negatives()
    with isolated() as (env, exe):
        exercise(env, exe, "sibling package", local())
    for tls in (False, True):
        with isolated() as (env, exe), mirror(env, tls) as srv:
            command = 'curl -qfsS --noproxy "*" "$1/install.sh" | bash -s -- --json'
            if not tls:
                command += ' --source "$1"'
            exercise(
                env,
                exe,
                "HTTPS" if tls else "loopback HTTP",
                ["bash", "-o", "pipefail", "-c", command, "installer", srv.url],
            )
            assert srv.requests == ["/release/install.sh", f"/release/{PACKAGE.name}"]


if __name__ == "__main__":
    main()
