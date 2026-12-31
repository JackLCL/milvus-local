"""Check language identification against a disposable Local install, including cold failures.

Run with tests/sdk/prepare.sh's Python. Use --baseline for the stock release or
--candidate PATH.run --model PATH.bin for the split-model build. The only model
server is private loopback, with a known-good payload and two injected faults.
"""

import argparse
import hashlib
import json
import shutil
import socket
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from pymilvus import DataType, Function, FunctionType, MilvusClient
from pymilvus.exceptions import MilvusException

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "out/milvus"
NAME = "local_test_lingua"
TEXTS = [
    "A fox searches for the quickest rabbits in the forest.",
    "这是一个中文测试",
    "Voici un exemple de phrase française.",
    "Pablo habla español en la casa.",
]
LINGUA = [
    ["fox", "search", "quickest", "rabbit", "forest"],
    ["这是", "一个", "中文", "测试"],
    ["Voici", "un", "exemple", "de", "phrase", "française."],
    ["Pablo", "habla", "español", "en", "la", "casa."],
]
# With this mapping Whatlang calls the second language Mandarin, so its
# tokenizer falls back to standard. This distinguishes a silent fallback.
WHATLANG = [LINGUA[0], [TEXTS[1]], *LINGUA[2:]]


def params(identifier=None):
    tokenizer = {
        "type": "language_identifier",
        "analyzers": {
            "default": {"tokenizer": "standard"},
            "English": {"type": "english"},
            "Chinese": {"tokenizer": "jieba"},
            "other": {"tokenizer": "whitespace"},
        },
        "mapping": {"French": "other", "Spanish": "other"},
    }
    if identifier is not None:
        tokenizer["identifier"] = identifier
    return {"tokenizer": tokenizer}


def analyze(db, expected, **kwargs):
    result = db.run_analyzer(TEXTS, timeout=120, **kwargs)
    actual = [r.tokens for r in result]
    assert actual == expected, actual


def create(db):
    schema = db.create_schema(auto_id=False)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field(
        "text",
        DataType.VARCHAR,
        max_length=256,
        enable_analyzer=True,
        enable_match=True,
        analyzer_params=params({"type": "lingua"}),
    )
    schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
    schema.add_function(Function("full_text", FunctionType.BM25, ["text"], ["sparse"]))
    idx = db.prepare_index_params()
    idx.add_index(
        field_name="sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25"
    )
    db.create_collection(
        NAME, schema=schema, index_params=idx, consistency_level="Strong", timeout=120
    )


def verify(db):
    db.load_collection(NAME, timeout=120)
    result = db.query(NAME, filter="", output_fields=["count(*)"])
    assert result[0]["count(*)"] == len(TEXTS), result
    analyze(db, LINGUA, collection_name=NAME, field_name="text")
    for i, query in enumerate(
        ("quickest rabbits", "中文", "un exemple", "en la casa.")
    ):
        hits = db.search(NAME, data=[query], anns_field="sparse", limit=1)[0]
        assert hits and hits[0]["id"] == i, (i, hits)
    matches = db.query(NAME, filter='TEXT_MATCH(text, "中文")', output_fields=["id"])
    assert [row["id"] for row in matches] == [1], matches
    print("EN/ZH/FR/ES field tokens, BM25 top-1 IDs and Chinese TEXT_MATCH PASS")


class Mirror(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        server = self.server
        mode = server.mode
        server.requests.append(mode)
        if mode == "offline" or self.path != "/" + server.model.name:
            self.send_error(503)
            return
        with server.model.open("rb") as stream:
            self.send_response(200)
            self.send_header("Content-Length", str(server.model.stat().st_size))
            self.end_headers()
            if mode == "truncated":
                self.wfile.write(stream.read(1024))
                return
            if mode == "corrupt":
                self.wfile.write(bytes([stream.read(1)[0] ^ 1]))
            shutil.copyfileobj(stream, self.wfile)


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").digest()


def check(home, installer, server):
    model = server.model
    asset = model.name if model else "unused.bin"
    cache = home / ".milvus/models" / asset
    direct = installer.name == "milvus"
    cli = installer if direct else home / "milvus"
    env = {
        "HOME": str(home),
        "PATH": f"{cli.parent}:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "MILVUS_LOCAL_LINGUA_URL": f"http://127.0.0.1:{server.server_port}/{asset}",
    }
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    uri = f"http://127.0.0.1:{port}"

    def run(*args, **settings):
        r = subprocess.run(
            [*args, "--json"],
            cwd=home,
            env={**env, **settings},
            timeout=245,
            stdout=subprocess.PIPE,
        )
        if r.returncode:
            raise RuntimeError(r.stdout.decode(errors="replace"))
        return json.loads(r.stdout)

    def connect(state):
        assert state["ready"] and state["uri"] == uri
        assert Path(state["data"]) == home / ".milvus/data"
        return closing(MilvusClient(uri=uri, timeout=120))

    def fault(mode, operation):
        server.mode = mode
        begin = len(server.requests)
        try:
            operation()
        except MilvusException as exc:
            assert "lingua" in str(exc).lower(), exc
            assert mode in server.requests[begin:], server.requests
            assert not cache.exists()
            assert run(cli, "status")["pid"] == first["pid"]
            print(mode, "rejected, service still alive, no cache published PASS")
        else:
            raise AssertionError(f"{mode} download should have failed")

    try:
        if not direct:
            subprocess.run([installer, cli], env=env, cwd=home, timeout=245, check=True)
        first = run(cli, MILVUS_LOCAL_PORT=str(port))
        if direct:
            assert not (home / ".local/bin/milvus").exists()
            assert not any(
                p.name == "milvus" or ".so" in p.name
                for p in (home / ".milvus").rglob("*")
                if p.is_file()
            )
            print("Standalone executable with no extracted native libraries PASS")
        with connect(first) as db:
            assert not db.list_collections()
            for identifier in (None, "whatlang", {"type": "whatlang"}):
                analyze(db, WHATLANG, analyzer_params=params(identifier))
            assert not server.requests and not cache.exists()
            print("Start, default and explicit Whatlang without a download PASS")
            if model:
                fault(
                    "truncated",
                    lambda: analyze(db, LINGUA, analyzer_params=params("lingua")),
                )
                fault("corrupt", lambda: create(db))
                assert not db.has_collection(NAME)
                analyze(db, WHATLANG, analyzer_params=params())
                server.mode = "valid"
            with ThreadPoolExecutor(max_workers=2) as workers:
                jobs = [
                    workers.submit(analyze, db, LINGUA, analyzer_params=params(kind))
                    for kind in ("lingua", {"type": "lingua"})
                ]
                for job in jobs:
                    job.result()
            if model:
                assert server.requests.count("valid") == 1, server.requests
                assert sha256(cache) == sha256(model)
                print(
                    "Concurrent first use fetched one verified",
                    cache.stat().st_size,
                    "byte model",
                )
            print("Lingua string and object token equivalence PASS")
            server.mode = "offline"
            create(db)
            data = [{"id": i, "text": text} for i, text in enumerate(TEXTS)]
            assert db.insert(NAME, data)["insert_count"] == len(data)
            db.flush(NAME, timeout=90)
            verify(db)
        print("Restart while mirror unavailable")
        with connect(run(cli, "restart")) as db:
            verify(db)
            analyze(db, LINGUA, analyzer_params=params("lingua"))
        assert "offline" not in server.requests, server.requests
        print("Offline reopen without another request PASS")
        if model:
            # Never modify an inode that is still mapped by a live engine.
            assert run(cli, "stop")["status"] == "stopped"
            tmp = cache.with_suffix(".damaged")
            tmp.write_bytes(b"truncated in a stopped disposable instance")
            tmp.replace(cache)
            server.mode = "valid"
            with connect(run(cli)) as db:
                verify(db)
            assert server.requests.count("valid") == 2, server.requests
            assert sha256(cache) == sha256(model)
            print(
                "Damaged cache replaced after verified re-download, data and tokens intact PASS"
            )
    finally:
        if cli.exists():
            assert run(cli, "stop")["status"] == "stopped"


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=PKG)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model", type=Path)
    mode.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    if args.model and not args.model.is_file():
        parser.error("Expected a known-good model file")
    with ThreadingHTTPServer(("127.0.0.1", 0), Mirror) as server:
        server.requests = []
        server.mode = "offline"
        server.model = args.model
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory(
                dir=ROOT / ".cache", prefix="lingua-"
            ) as tmp:
                check(Path(tmp), args.candidate.resolve(strict=True), server)
        finally:
            server.shutdown()
            thread.join()
