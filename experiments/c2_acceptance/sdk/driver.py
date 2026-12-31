"""Paired SDK experiment on disposable localhost services. No existing URI accepted."""

import concurrent.futures
import contextlib
import hashlib
import json
import os
import signal
import subprocess as sp
import sys
from pathlib import Path

from pymilvus import DataType, MilvusClient, __version__

if not __debug__:
    raise RuntimeError("Python assertions are required")
HERE = Path(__file__).resolve().parent
BASE = HERE.parents[2]
SDK = BASE / ".cache/testsdk"
ENGINE = BASE / "out/milvus"
ENGINE_SHA = os.getenv("C2_SHA") or json.loads((BASE / "out/manifest.json").read_text())["sha256"]
IMAGE = "sha256:ac984671b9c46e84b401971706fea9dd5b14876faffe5606fb7d1bc6a472cb98"
sys.path.insert(0, str(HERE.parent))
from pair import instance  # noqa: E402 - shared isolated fixture

EXPECTED = dict(
    missing=100,
    created=True,
    indexes=["visible"],
    loaded=True,
    inserted=3,
    search=[11, 22, 33],
    filtered=[22, 33],
    query=["11:beta", "22:alpha", "33:alpha"],
    get=["22:alpha"],
    bad_filter=1100,
    upserted=1,
    updated=["11:beta", "22:更新", "33:alpha"],
    deleted=1,
    remaining=["11:beta", "22:更新"],
    flushed=True,
    released=True,
    reloaded=["11:beta", "22:更新"],
    reconnected=["11:beta", "22:更新"],
    absent=True,
    cross_insert=1,
    cross_query=[
        "9007199254740993:Node中文",
        "9007199254740995:Go中文",
        "9007199254740997:Java中文",
        "9007199254740999:Python中文",
    ],
    cross_search=[
        "9007199254740993",
        "9007199254740995",
        "9007199254740997",
        "9007199254740999",
    ],
)
VERSIONS = dict(node="3.0.13", go="3.0.1", java="3.0.15", async_python="3.0.7")
OUT = Path(sys.argv[2]).resolve()
assert OUT.is_dir()


def checked_bytes(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(uri, name, phase):
    addr = uri.removeprefix("http://")
    args = dict(
        go=[str(OUT / "gopair"), addr],
        node=["node", HERE / "pair.js", addr],
        java=[
            "java",
            "-XX:ActiveProcessorCount=2",
            "-cp",
            str(OUT) + ":" + (SDK / "classpath").read_text().strip(),
            "Pair",
            uri,
        ],
        async_python=[sys.executable, "-Bu", HERE / "pair_async.py", uri],
    )[name]
    if phase == "read":
        args.append("read")
    logfile = OUT / (sys.argv[1] + "-" + name + "-" + phase + ".log")
    with logfile.open("w") as f:
        try:
            result = sp.run(args, stdout=f, stderr=sp.STDOUT, timeout=135, cwd=OUT)
            status = result.returncode
        except sp.TimeoutExpired:
            status = "timeout"
    got = {}
    for line in logfile.read_text(errors="replace").splitlines():
        if line.startswith("PAIR "):
            key, value = json.loads(line[5:])
            assert key in EXPECTED and key not in got
            got[key] = value
    return dict(exit=status, checks=got)


def execute(which):
    requested = list(VERSIONS)
    assert __version__ == VERSIONS["async_python"]
    node = SDK / "node_modules/@zilliz/milvus2-sdk-node/package.json"
    assert json.loads(node.read_text())["version"] == VERSIONS["node"]
    assert (
        "milvus-sdk-java-" + VERSIONS["java"] + ".jar"
        in (SDK / "classpath").read_text()
    )
    mod = sp.check_output(["go", "version", "-m", OUT / "gopair"], text=True)
    assert "github.com/milvus-io/milvus/client/v3\tv" + VERSIONS["go"] + "\t" in mod
    if which == "local":
        assert checked_bytes(ENGINE) == ENGINE_SHA
    else:
        assert which == "compose"
        assert (
            sp.check_output(
                [
                    "docker",
                    "image",
                    "inspect",
                    "milvusdb/milvus:v3.0.8",
                    "--format",
                    "{{.Id}}",
                ],
                text=True,
            ).strip()
            == IMAGE
        )
    with instance(which, OUT) as uri:
        with contextlib.closing(MilvusClient(uri, timeout=15)) as db:
            version = db.get_server_version()
            assert version == "3.0.8" and db.list_collections() == []
            shared = "pair_interop"
            schema = db.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("id", DataType.INT64, is_primary=True)
            schema.add_field("vector", DataType.FLOAT_VECTOR, dim=4)
            schema.add_field("label", DataType.VARCHAR, max_length=128)
            index = db.prepare_index_params()
            index.add_index(
                field_name="vector",
                metric_type="COSINE",
                index_type="FLAT",
                index_name="shared",
            )
            db.create_collection(
                shared, schema=schema, consistency_level="Strong", index_params=index
            )
            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                writes = {n: pool.submit(run, uri, n, "write") for n in requested}
                results = {k: v.result() for k, v in writes.items()}
                db.flush(shared, timeout=60)
                db.release_collection(shared)
                db.load_collection(shared, timeout=60)
                reads = {n: pool.submit(run, uri, n, "read") for n in requested}
                for name, v in reads.items():
                    got = v.result()
                    assert not set(got["checks"]).intersection(results[name]["checks"])
                    results[name]["checks"].update(got["checks"])
                    results[name]["exit"] = results[name]["exit"] or got["exit"]
            db.drop_collection(shared)
            leftover = sorted(db.list_collections())
    data = dict(
        server=version,
        artifact=ENGINE_SHA if which == "local" else IMAGE,
        clients=results,
        leftover=leftover,
    )
    (OUT / (which + ".json")).write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    )


def compare():
    data = [
        json.loads((OUT / (name + ".json")).read_text())
        for name in ["local", "compose"]
    ]
    for row, artifact in zip(data, (ENGINE_SHA, IMAGE)):
        assert row["artifact"] == artifact and row["server"] == "3.0.8"
    pair = {}
    total = 0
    passed = 0
    for n, version in VERSIONS.items():
        a, b = (x["clients"].get(n, dict(exit="absent", checks={})) for x in data)
        cases = {}
        for k, x in EXPECTED.items():
            u, v = (r["checks"].get(k) for r in (a, b))
            if u is None or v is None:
                result = "missing"
            elif json.dumps(u) != json.dumps(v):
                result = "different"
            elif json.dumps(u) != json.dumps(x):
                result = "both_unexpected"
            else:
                result = "pass"
            total += 1
            passed += result == "pass"
            cases[k] = dict(result=result, expected=x, local=u, compose=v)
        pair[n] = dict(
            sdk_version=version,
            local_exit=a["exit"],
            compose_exit=b["exit"],
            cases=cases,
        )
    ok = (
        total == passed
        and not any(x["leftover"] for x in data)
        and all(x["clients"][n]["exit"] == 0 for n in pair for x in data)
    )
    report = dict(
        ok=ok,
        total=total,
        passed=passed,
        local=data[0]["artifact"],
        compose=data[1]["artifact"],
        server_version="3.0.8",
        leftovers=[x["leftover"] for x in data],
        clients=pair,
    )
    (OUT / "result.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    )
    print(f"{passed}/{total} SDK checks passed")
    for key, v in pair.items():
        print(
            key,
            v["sdk_version"],
            v["local_exit"],
            v["compose_exit"],
            [(k, z["result"]) for k, z in v["cases"].items() if z["result"] != "pass"],
        )
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if sys.argv[1] == "compare":
        compare()
    else:
        execute(sys.argv[1])
