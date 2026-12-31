"""Paired functional probes for the private, unmodified C2 and stock Compose binaries."""

# Install the gRPC observer before importing the SDK and shared test fixtures.
# ruff: noqa: E402
import contextlib
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

import grpc
from grpc import UnaryUnaryClientInterceptor

if not __debug__:
    raise RuntimeError("Assertions must be enabled")
os.umask(0o077)
base = Path(__file__).resolve().parents[3]
D = base / "out"
engine = D / "milvus"
model = base / "out/compact-v2/lingua-3.0.8-amd64.bin"
group, side, out = sys.argv[1:]
assert side in ("local", "compose") and group in ("core", "extra", "advanced")
out = Path(out).resolve()
journal = out / f"{group}.{side}.jsonl"
events = journal.open("x", encoding="utf8")


def emit(**kwargs):
    print(
        json.dumps(kwargs, sort_keys=True, ensure_ascii=False, allow_nan=False),
        file=events,
        flush=True,
    )


def digest(f):
    with open(f, "rb") as fd:
        return hashlib.file_digest(fd, "sha256").hexdigest()


def on_sigterm(*_):
    raise SystemExit(143)


signal.signal(signal.SIGTERM, on_sigterm)
if side == "local":
    assert os.getpid() == 1 and not (engine.parent / model.name).exists()

# Transparent observer on the gRPC transport. Does not change requests or replies.
sent = set()


class Observe(UnaryUnaryClientInterceptor):
    def intercept_unary_unary(self, continuation, details, request):
        sent.add(details.method.split("/")[-1])
        return continuation(details, request)


new_channel = grpc.insecure_channel


def instrument(*a, **kw):
    return grpc.intercept_channel(new_channel(*a, **kw), Observe())


grpc.insecure_channel = instrument
sys.path[:0] = [str(base / "tests/sdk"), str(base / "tests"), str(base / "benchmark")]
import field_matrix
import lingua
import pymilvus
import suite
import targets
import transfer
from minio import Minio
from pymilvus import MilvusClient


def case(name, fun):
    global sent
    sent = set()
    start = time.monotonic()
    try:
        result = fun()
        if result is None:
            result = "ok"
        json.dumps(result, allow_nan=False)
        report = dict(status="pass", result=result)
    except Exception as e:
        traceback.print_exc()
        report = dict(
            status="error",
            kind=type(e).__name__,
            code=str(getattr(e, "code", ""))[:20],
            message=str(e)
            .replace(str(work), "[temp]")
            .replace(str(base), "[local]")[:260],
        )
    report.update(
        case=name, rpc=sorted(sent), seconds=round(time.monotonic() - start, 3)
    )
    emit(**report)
    print(name, report["status"], report["seconds"])
    return report["status"] == "pass"


@contextlib.contextmanager
def service(configured):
    if side == "compose":
        original = targets.services

        def factory(key, secret):
            entry, spec = original(key, secret)
            spec[entry]["environment"]["AWS_EC2_METADATA_DISABLED"] = "true"
            spec["minio"]["environment"]["MINIO_UPDATE"] = "off"
            return entry, spec

        targets.services = factory
        try:
            with targets.target(default_mq=True) as fixture:
                yield fixture
        finally:
            targets.services = original
        return
    home = work / ("with_resource" if configured else "default")
    home.mkdir()
    env = dict(HOME=str(home), TMPDIR=str(home), PATH="/usr/bin:/bin", LANG="C.UTF-8")
    if configured:
        env["MILVUS_LOCAL_LINGUA_URL"] = model.as_uri()

    def run(*args):
        return json.loads(
            subprocess.check_output(
                [engine, *args, "--json"], cwd=home, env=env, timeout=150, text=True
            )
        )

    state = run()
    cold = group in ("core", "advanced") and not configured
    cache = home / ".milvus/models" / model.name
    if cold:
        assert not cache.exists() and "MILVUS_LOCAL_LINGUA_URL" not in env
    try:
        assert (
            state["ready"]
            and state["uri"] == "http://127.0.0.1:19530"
            and state["version"] == "3.0.8"
        )
        p = Path(state["data"])
        assert p == home / ".milvus/data"
        settings = json.loads((p / "instance.json").read_text())
        store = Minio(
            "127.0.0.1:" + str(settings["s3_port"]),
            access_key=settings["access_key"],
            secret_key=settings["secret_key"],
            secure=False,
            region="us-east-1",
        )
        assert store.bucket_exists(targets.BUCKET)
        yield state["uri"], store
        if cold:
            verified = cache.is_file() and digest(cache) == digest(model)
            emit(cold_model=verified, configured=False, cache_on_start=False,
                 size=cache.stat().st_size if verified else 0)
    finally:
        assert not run("stop")["ready"]


def language(c, default):
    def analyze(ident):
        result = [
            r.tokens
            for r in c.run_analyzer(
                lingua.TEXTS, analyzer_params=lingua.params(ident), timeout=45
            )
        ]
        assert result == (
            lingua.WHATLANG if ident in (None, "whatlang") else lingua.LINGUA
        ), result
        return result

    if default:
        case("defaults.whatlang", lambda: analyze(None))
        case("defaults.whatlang_explicit", lambda: analyze("whatlang"))
        if side=="local":
            assert not (work / "default/.milvus/models" / model.name).exists()
        case("defaults.lingua", lambda: analyze("lingua"))
        case("defaults.lingua_object", lambda: analyze({"type": "lingua"}))
        case("defaults.service_after_analyzers", lambda: c.get_server_version())
        return
    case("resource.lingua", lambda: analyze("lingua"))
    case("resource.lingua_object", lambda: analyze({"type": "lingua"}))

    def corpus():
        lingua.create(c)
        rows = [dict(id=i, text=text) for i, text in enumerate(lingua.TEXTS)]
        assert c.insert(lingua.NAME, rows)["insert_count"] == len(rows)
        c.flush(lingua.NAME, timeout=120)
        lingua.verify(c)
        return dict(rows=len(rows), languages=["en", "zh", "fr", "es"], zh_match=[1])

    case("resource.lingua_bm25_text_match", corpus)


def core(c, uri, store):
    case("crud.autoid_schema_rest", lambda: suite.write(c, uri))
    case("vectors.hnsw_ivf_alias_partition", lambda: suite.indexes(c, True))
    for row in field_matrix.FIELDS:
        case("vectors." + row[0], lambda: field_matrix.check(c, "write", row))
    case("hybrid.bm25_dense_rrf", lambda: suite.text_search(c, True))
    language(c, False)
    case("snapshot.create_restore", lambda: suite.restore(c))

    def export():
        data, _, bundle, metadata = transfer.export(uri, store)
        assert data == suite.rows(c, suite.NOTES) and metadata in bundle
        return dict(manifest=True, rows=data)

    case("snapshot.export", export)

    def parquet():
        data = suite.rows(c, suite.NOTES)
        transfer.parquet_transfer(uri, store, c, data)
        return suite.rows(c, "test_parquet")

    case("import.parquet", parquet)

    def roundtrip():
        assert suite.SNAPSHOT in c.list_snapshots(suite.NOTES)
        return c.list_snapshots(suite.NOTES)

    case("snapshot.list", roundtrip)
    if side == "local":
        assets = list((work / "with_resource/.milvus/models").glob("*.bin"))
        assert len(assets) == 1 and digest(assets[0]) == digest(model)


def main():
    global work
    sha = digest(engine)
    assert (
        sha
        == json.loads((D / "manifest.json").read_text())["sha256"]
        == os.environ["C2_SHA"]
    )
    assert (
        digest(model)
        == "528281446dd2eda498bde3448b7c0a6badf05551e1b8cdb23625d40733c76ef3"
    )
    assert pymilvus.__version__ == "3.0.7"
    image = "sha256:ac984671b9c46e84b401971706fea9dd5b14876faffe5606fb7d1bc6a472cb98"
    if side == "compose":
        assert (
            subprocess.check_output(
                ["docker", "image", "inspect", "--format", "{{.Id}}", targets.MILVUS],
                text=True,
            ).strip()
            == image
        )
    emit(
        group=group,
        side=side,
        artifact=sha if side == "local" else image,
        driver=pymilvus.__version__,
    )
    with tempfile.TemporaryDirectory(dir=out) as root:
        work = Path(root)
        transfer.CACHE = work
        os.chdir(work)
        if group == "core" and side == "local":
            with (
                service(False) as (uri, _),
                contextlib.closing(MilvusClient(uri=uri, timeout=45)) as c,
            ):
                language(c, True)
        with (
            service(group == "core") as (uri, store),
            contextlib.closing(MilvusClient(uri=uri, timeout=45)) as c,
        ):
            assert c.get_server_version() == "3.0.8" and c.list_collections() == []
            emit(version="3.0.8", mq="woodpecker" if side == "local" else "rocksmq")
            if group == "core":
                if side == "compose":
                    language(c, True)
                core(c, uri, store)
            elif group == "advanced":
                from advanced import advanced

                advanced(c, case)
            else:
                from extra import extra

                extra(c, case)
    emit(complete=True)


if __name__ == "__main__":
    main()
