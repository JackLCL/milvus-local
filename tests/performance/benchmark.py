"""Measure a fresh Milvus Local package, verify every row, restart and repeat reads."""

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import subprocess
import sys
import tempfile
import time
from time import perf_counter as clock

import numpy as np
import pymilvus
from pymilvus import DataType, MilvusClient

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out"
PKG = OUT / "milvus.run"
N, DIM, Q, K, WARM = 10_000, 384, 256, 10, 16
COL = "LocalBenchmark"
STRONG = dict(consistency_level="Strong", timeout=30)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check_artifacts():
    release = json.loads((OUT / "release.json").read_text())
    manifest = json.loads((OUT / "manifest.json").read_text())
    engine = OUT / "milvus"
    assert PKG.stat().st_size == release["bytes"] and sha(PKG) == release["sha256"]
    assert engine.stat().st_size == manifest["bytes"] == release["raw"]
    assert sha(engine) == manifest["sha256"] == release["engine"]
    return {key: release[key] for key in ("bytes", "sha256", "raw", "engine")}


def dataset():
    rng = np.random.default_rng(818)
    centers = rng.standard_normal((100, DIM), dtype=np.float32)

    def draw(n):
        x = rng.standard_normal((n, DIM), dtype=np.float32)
        x += centers[rng.integers(len(centers), size=n)] * 0.8
        return x / np.linalg.norm(x, axis=1, keepdims=True)

    def normalized64(a):
        v = a.astype(np.float64)
        return v / np.linalg.norm(v, axis=1, keepdims=True)

    base, q = draw(N), draw(Q)
    truth = np.argsort(-(normalized64(q) @ normalized64(base).T), axis=1)[:, :K]
    return base, q.tolist(), truth.tolist()


def measure(items, operation, samples):
    latencies, results = [], []
    wall = clock()
    for item in items:
        start = clock()
        results.append(operation(item))
        latencies.append(1000 * (clock() - start))
    seconds = clock() - wall
    p50, p95, p99 = np.percentile(latencies, [50, 95, 99]).tolist()
    stats = dict(
        requests=len(items),
        seconds=seconds,
        qps=len(items) / seconds,
        p50_ms=p50,
        p95_ms=p95,
        p99_ms=p99,
        max_ms=max(latencies),
    )
    if samples:
        stats["samples_ms"] = latencies
    return stats, results


def verify_index(client):
    index = client.describe_index(COL, "ann", timeout=20)
    if not index:
        return False
    if index["state"] == "Failed":
        raise RuntimeError(f"HNSW build failed: {index}")
    assert index["index_type"] == "HNSW" and index["metric_type"] == "COSINE"
    assert int(index["M"]) == 16 and int(index["efConstruction"]) == 128
    return (
        index["state"] == "Finished"
        and index["total_rows"] == N
        and index["indexed_rows"] == N
        and index["pending_index_rows"] == 0
    )


def write(client, x, samples):
    schema = MilvusClient.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field("label", DataType.VARCHAR, max_length=50)
    schema.add_field("vector", DataType.FLOAT_VECTOR, dim=DIM)
    client.create_collection(COL, schema=schema, **STRONG)
    records = [dict(id=i, label=f"row-{i}", vector=v) for i, v in enumerate(x.tolist())]
    report = {}
    for name, lo, hi, size in (("single", 0, 200, 1), ("batch", 200, N, 200)):
        chunks = [records[i : i + size] for i in range(lo, hi, size)]
        stats, acks = measure(
            chunks, lambda rows: client.insert(COL, rows, timeout=30), samples
        )
        for rows, ack in zip(chunks, acks):
            assert ack["insert_count"] == size and list(ack["ids"]) == [
                r["id"] for r in rows
            ]
        report[name] = dict(
            stats, rows_per_request=size, rows_per_s=stats["qps"] * size
        )
    start = clock()
    client.flush(COL, timeout=120)
    report["flush_s"] = clock() - start
    params = client.prepare_index_params()
    params.add_index(
        "vector",
        index_name="ann",
        index_type="HNSW",
        metric_type="COSINE",
        params=dict(M=16, efConstruction=128),
    )
    start = clock()
    client.create_index(COL, params, sync=False, timeout=60)
    while not verify_index(client):
        if clock() - start > 180:
            raise TimeoutError("HNSW did not finish indexing all rows")
        time.sleep(0.05)
    report["index_s"] = clock() - start
    report["index_rows_per_s"] = N / report["index_s"]
    return report


def read(client, base, queries, truth, samples):
    def search(q):
        result = client.search(
            COL,
            data=[q],
            anns_field="vector",
            limit=K,
            search_params=dict(metric_type="COSINE", params={"ef": 128}),
            **STRONG,
        )
        return [int(hit["id"]) for hit in result[0]]

    def query(i):
        rows = client.query(
            COL, filter=f"id == {i}", output_fields=["id", "label"], **STRONG
        )
        return [(r["id"], r["label"]) for r in rows]

    for i in range(WARM):
        assert len(search(queries[i])) == K and query(i) == [(i, f"row-{i}")]
    stats, hits = measure(queries, search, samples)
    assert all(
        len(ids) == len(set(ids)) == K and 0 <= min(ids) <= max(ids) < N for ids in hits
    )
    counts = [len(set(ids) & set(ref)) for ids, ref in zip(hits, truth)]
    recall = sum(counts) / (Q * K)
    ids = np.random.default_rng(889).choice(N, Q, replace=False).tolist()
    lookups, rows = measure(ids, query, samples)
    assert rows == [[(i, f"row-{i}")] for i in ids]
    # Known source vectors must resolve to their own IDs before and after restart.
    for i in range(0, N, N // 10):
        assert search(base[i].tolist())[0] == i
    return dict(search=stats, recall_at_10=recall, query=lookups)


def scan(client, source):
    count = client.query(COL, filter="", output_fields=["count(*)"], **STRONG)
    assert count[0]["count(*)"] == N
    actual = np.empty_like(source)
    for i in range(0, N, 500):
        rows = sorted(
            client.query(
                COL,
                filter=f"id >= {i} and id < {i + 500}",
                output_fields=["id", "label", "vector"],
                **STRONG,
            ),
            key=lambda r: r["id"],
        )
        assert [r["id"] for r in rows] == list(range(i, i + 500))
        assert all(r["label"] == f"row-{r['id']}" for r in rows)
        actual[i : i + 500] = np.asarray([r["vector"] for r in rows], np.float32)
    assert actual.tobytes() == source.tobytes(), "float32 data changed"
    return hashlib.sha256(actual.tobytes()).hexdigest()


def idle(pid):
    proc = Path("/proc", str(pid))

    def cpu_time():
        fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

    time.sleep(2)
    before = cpu_time()
    start = clock()
    time.sleep(5)
    seconds = clock() - start
    stats = dict(
        seconds=seconds, cpu_pct_of_one_core=100 * (cpu_time() - before) / seconds
    )
    for line in (proc / "status").read_text().splitlines():
        key, _, val = line.partition(":")
        if key in ("VmRSS", "VmHWM", "RssAnon", "RssFile"):
            stats[key + "_bytes"] = int(val.split()[0]) * 1024
    return stats


def benchmark(d, report, samples):
    x, queries, truth = dataset()
    exe, store = d / "milvus", d / "instance"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        HOME=str(d),
        TMPDIR=str(d),
        PATH=os.defpath,
        MILVUS_LOCAL_HOME=str(store),
        MILVUS_LOCAL_PORT=str(port),
    )

    def call(*args):
        result = subprocess.run(args, env=env, cwd=d, capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError(
                f"CLI exited {result.returncode}: {(result.stdout or result.stderr)[:500]!r}"
            )
        return json.loads(result.stdout) if result.stdout.strip() else None

    def identity():
        st = exe.stat()
        assert st.st_size == report["artifacts"]["raw"] and st.st_mode & 0o7777 == 0o700
        return st.st_dev, st.st_ino, st.st_ctime_ns, st.st_mtime_ns

    start = clock()
    call(PKG, exe)
    report["install_s"] = clock() - start
    original = identity()
    for phase in ("fresh", "restart"):
        print("Benchmark:", phase, file=sys.stderr)
        run = report[phase] = {}
        pid = client = None
        try:
            launch = clock()
            info = call(exe, "--json")
            run["launch_s"] = clock() - launch
            pid = info["pid"]
            assert info["ready"] and info["uri"] == f"http://127.0.0.1:{port}"
            assert Path(info["data"]) == store / "data"
            client = MilvusClient(uri=info["uri"], timeout=30)
            names = [] if phase == "fresh" else [COL]
            assert client.list_collections(timeout=30) == names
            run["launch_to_sdk_s"] = clock() - launch
            if phase == "fresh":
                report["install_to_sdk_s"] = clock() - start
            run["server"] = client.get_server_version()
            run["local"] = info["local_version"]
            assert run["server"] == info["version"]
            repeat = clock()
            call(PKG, exe)
            run["reinstall_s"] = clock() - repeat
            assert identity() == original and sha(exe) == report["artifacts"]["engine"]
            for state in (call(exe, "--json"), call(exe, "status", "--json")):
                assert (
                    state["ready"]
                    and state["pid"] == pid
                    and state["uri"] == info["uri"]
                )
            if phase == "fresh":
                report["empty_idle"] = idle(pid)
                report["write"] = write(client, x, samples)
            load = clock()
            client.load_collection(COL, timeout=120)
            run["load_s"] = clock() - load
            assert verify_index(client)
            run.update(read(client, x, queries, truth, samples))
            run["verified_vectors_sha256"] = scan(client, x)
            run["loaded_idle"] = idle(pid)
        finally:
            try:
                if client is not None:
                    client.close()
            finally:
                stop = clock()
                assert call(exe, "stop", "--json")["status"] == "stopped"
                if pid is not None:
                    assert os.waitpid(pid, 0) == (pid, 0)
                run["stop_s"] = clock() - stop
                assert call(exe, "status", "--json")["status"] == "stopped"
    files = [f.stat() for f in (store / "data").rglob("*") if f.is_file()]
    report["data"] = dict(
        files=len(files),
        allocated_bytes=sum(f.st_blocks * 512 for f in files),
        logical_bytes=sum(f.st_size for f in files),
    )
    assert files and sha(exe) == report["artifacts"]["engine"]


def main():
    if not __debug__:
        raise RuntimeError("Do not disable validation with Python -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--samples",
        action="store_true",
        help="Include individual RPC latencies in JSON",
    )
    args = parser.parse_args()
    os.umask(0o077)
    # PR_SET_CHILD_SUBREAPER lets us check the real exit status of our detached service.
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):
        raise RuntimeError("Linux child subreaper support is required")
    report = dict(
        artifacts=check_artifacts(),
        index=dict(kind="HNSW", metric="COSINE", M=16, efConstruction=128, ef=128, k=K),
        sdk=pymilvus.__version__,
        numpy=np.__version__,
        python=platform.python_version(),
        architecture=platform.machine(),
        available_cpus=len(os.sched_getaffinity(0)),
        rows=N,
        dimension=DIM,
        queries=Q,
        warmup=WARM,
        seed=818,
    )
    with tempfile.TemporaryDirectory(
        dir=ROOT / ".cache", prefix="performance-"
    ) as directory:
        benchmark(Path(directory), report, args.samples)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
