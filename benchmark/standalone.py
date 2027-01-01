"""Black-box comparison of packaged Local vs the matching Compose Standalone.

Run from the repository root with the tests/sdk virtual environment.
See tests/performance/README.md for the separate release comparison.
"""

import argparse
import concurrent.futures as futures
from contextlib import closing, contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache/perf"
RUN = "milvus.run"
PACKAGE = ROOT / "out" / RUN
sys.path.insert(0, str(ROOT / "tests/sdk"))
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
import numpy as np  # noqa: E402
from pymilvus import (  # noqa: E402
    MilvusClient,
    Collection,
    CollectionSchema,
    FieldSchema,
    DataType,
    connections,
    utility,
    __version__,
)
from targets import services, MILVUS, post  # noqa: E402
from search_load import compare, server_cpu  # noqa: E402


def record(**kwargs):
    print(json.dumps(kwargs), flush=True)


@contextmanager
def local(work, cpus, package=PACKAGE):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(HOME=str(work), PATH=os.environ["PATH"], MILVUS_LOCAL_PORT=str(port))
    cli = work / ".local/bin/milvus"
    cli.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        subprocess.run(["taskset", "-c", cpus, package, cli], env=env, check=True, timeout=180)
        info = json.loads(
            subprocess.check_output(
                ["taskset", "-c", cpus, cli, "--json"], env=env, timeout=180
            )
        )
        assert info["ready"] and info["version"] == "3.0.8"
        assert os.sched_getaffinity(info["pid"]) == cpu_set(cpus)
        yield info["uri"], [info["pid"]]
    finally:
        if cli.exists():
            subprocess.run(
                [cli, "stop", "--json"],
                check=True,
                env=env,
                stdout=subprocess.DEVNULL,
                timeout=120,
            )


def cpu_set(s):
    a, b = s.split("-")
    return set(range(int(a), int(b) + 1))


@contextmanager
def standalone(work, cpus, auto=True, *, wp_interval=None):
    if os.environ.get("DOCKER_HOST") or not subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True,
    ).strip().startswith("unix://"):
        raise RuntimeError("expected a local Docker context")
    project = "mlperf-" + secrets.token_hex(6)
    _, spec = services(secrets.token_hex(9), secrets.token_hex(20))
    server = spec["standalone"]
    # Undo the smoke-test-only server limits. Give the entire deployment,
    # including both deps, one CPU set matching the Local allocation.
    for key in ("cpus", "mem_limit"):
        del server[key]
    for key in ("GOMAXPROCS", "OMP_NUM_THREADS"):
        del server["environment"][key]
    if auto:
        for key in ("MQ_TYPE", "WOODPECKER_STORAGE_TYPE"):
            del server["environment"][key]
    elif wp_interval:
        # Optional control only. Keep Compose "auto" and the primary
        # Woodpecker baseline untouched unless requested on the command line.
        server["environment"]["WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXINTERVAL"] = (
            wp_interval
        )
    for role, target in [
        ("minio", "/data"),
        ("etcd", "/etcd"),
        ("standalone", "/var/lib/milvus"),
    ]:
        store = work / role
        store.mkdir()
        spec[role].update(
            cpuset=cpus, volumes=[f"{store}:{target}"], user=f"{os.getuid()}:999"
        )
    del spec["minio"]["ports"]

    def compose(*args):
        return subprocess.check_output(
            ["docker", "compose", "-p", project, "-f", "-", *args],
            input=json.dumps({"services": spec}),
            text=True,
            timeout=150,
        ).strip()

    try:
        compose("up", "-d", "--pull", "never", "--no-build")
        uri = "http://" + compose("port", "standalone", "19530")
        for _ in range(90):
            if _ in (4, 12, 24) and compose("ps", "-q", "--status", "exited"):
                raise RuntimeError("Compose service exited")
            try:
                if post(uri, "collections/list", timeout=2) == []:
                    break
            except (OSError, RuntimeError):
                pass
            time.sleep(1)
        else:
            raise TimeoutError("standalone not ready")
        ids = compose("ps", "-q").splitlines()
        assert len(ids) == 3
        pids = [
            int(x)
            for x in subprocess.check_output(
                ["docker", "inspect", "-f", "{{.State.Pid}}", *ids], text=True
            ).splitlines()
        ]
        assert all(os.sched_getaffinity(pid) == cpu_set(cpus) for pid in pids)
        yield uri, pids
    finally:
        compose("down", "--volumes", "--timeout", "20")


N = 100_000
D = 384
Q = 512
COL = "perf"
INDEX = dict(
    index_type="HNSW", metric_type="COSINE", params={"M": 16, "efConstruction": 128}
)
PARAMS = {"metric_type": "COSINE", "params": {"ef": 128}}


def data():
    rng = np.random.default_rng(818)
    centers = rng.standard_normal((100, D), dtype=np.float32)

    def make(n):
        x = rng.standard_normal((n, D), dtype=np.float32)
        x += centers[rng.integers(0, len(centers), size=n)] * 0.8
        return x / np.linalg.norm(x, axis=1)[:, None]

    x = make(N)
    q = make(Q)
    truth = []
    for chunk in np.array_split(q, 16):
        truth.extend(np.argpartition(-(chunk @ x.T), 9, axis=1)[:, :10].tolist())
    return x, q, truth


def rss(pids):
    # Include children of Docker's init wrapper, count each process once.
    total = 0
    parents = set(pids)
    todo = list(pids)
    while todo:
        pid = todo.pop()
        try:
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    total += int(line.split()[1])
            for child in Path(f"/proc/{pid}/task/{pid}/children").read_text().split():
                if int(child) not in parents:
                    parents.add(int(child))
                    todo.append(int(child))
        except FileNotFoundError:
            continue
    return round(total / 1024, 1)


def local_memory(pid):
    # Linux reports these per process. Summing independent high-water marks
    # across the Compose containers would overstate the deployment peak.
    fields = {}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        key, _, value = line.partition(":")
        if key in ("VmHWM", "RssAnon"):
            fields[key] = round(int(value.split()[0]) / 1024, 1)
    return dict(peak_mib=fields["VmHWM"], anon_mib=fields["RssAnon"])


def ingest(name, uri, pids, x, serial=False):
    connections.connect(alias=name, uri=uri, timeout=30)
    schema = CollectionSchema(
        [
            FieldSchema("id", DataType.INT64, is_primary=True),
            FieldSchema("vector", DataType.FLOAT_VECTOR, dim=D),
        ]
    )
    c = Collection(
        COL, schema=schema, using=name, consistency_level="Strong", timeout=90
    )
    assert c.is_empty
    before = rss(pids)
    batches = []
    t = time.perf_counter()
    for i in range(0, N, 1000):
        a = time.perf_counter()
        res = c.insert([list(range(i, i + 1000)), x[i : i + 1000]], timeout=60)
        batches.append(time.perf_counter() - a)
        assert res.insert_count == 1000
    b = time.perf_counter()
    c.flush(timeout=120)
    end = time.perf_counter()
    assert c.num_entities == N
    record(
        target=name,
        phase="insert",
        rows=N,
        seconds=round(b - t, 3),
        rps=round(N / (b - t)),
        batch_p50_ms=round(np.median(batches) * 1000, 3),
        flush_s=round(end - b, 3),
        insert_flush_s=round(end - t, 3),
        before_mib=before,
    )
    if serial:
        connections.disconnect(name)
        return
    build_index(name, uri, pids, c)


def single_insert(name, uri, x):
    connections.connect(alias=name, uri=uri, timeout=30)
    c = Collection(COL, using=name)
    latencies = []
    for i in range(32):
        start = time.perf_counter()
        r = c.insert([[N + i], x[i : i + 1]], timeout=30)
        latencies.append(1000 * (time.perf_counter() - start))
        assert r.insert_count == 1
    c.flush(timeout=120)
    assert c.num_entities == N + 32
    record(
        phase="single_insert",
        target=name,
        n=len(latencies),
        p50_ms=round(np.median(latencies), 3),
        p95_ms=round(np.percentile(latencies, 95), 3),
    )
    connections.disconnect(name)


def build_index(name, uri, pids, c=None):
    if c is None:
        connections.connect(alias=name, uri=uri, timeout=30)
        c = Collection(COL, using=name)
    t = time.perf_counter()
    c.create_index("vector", INDEX, timeout=300)
    utility.wait_for_index_building_complete(COL, using=name, timeout=300)
    b = time.perf_counter()
    c.load(timeout=180)
    end = time.perf_counter()
    assert c.indexes[0].params["index_type"] == "HNSW"
    count = c.query(
        expr="id >= 0", output_fields=["count(*)"], consistency_level="Strong"
    )[0]["count(*)"]
    assert count == N
    record(
        target=name,
        phase="index",
        seconds=round(b - t, 3),
        load_s=round(end - b, 3),
        rows=count,
        rss_mib=rss(pids),
    )
    connections.disconnect(name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--variant",
        choices=("original", "compact", "compact-storage", "compact-v2"),
        default="original",
    )
    parser.add_argument("--auto", default="8-11")
    parser.add_argument("--local", default="12-15")
    parser.add_argument("--woodpecker", default="4-7")
    control = parser.add_mutually_exclusive_group()
    control.add_argument("--wp-10ms", dest="wp_interval", action="store_const", const="10ms")
    control.add_argument(
        "--wp-interval", choices=("1ms", "3ms", "10ms"),
        help="Optional control for the separate Compose Woodpecker instance only",
    )
    parser.add_argument(
        "--serial",
        action="store_true",
        help="serialize the three writes, index together, add single-row probes after reads",
    )
    args = parser.parse_args()
    cpus = {k: getattr(args, k) for k in ("auto", "local", "woodpecker")}
    assert all(len(cpu_set(c)) == 4 for c in cpus.values())
    assert len(set.union(*(cpu_set(c) for c in cpus.values()))) == 12
    os.sched_setaffinity(
        0, os.sched_getaffinity(0) - set.union(*(cpu_set(c) for c in cpus.values()))
    )
    CACHE.mkdir(parents=True, exist_ok=True)
    package = ROOT / "out" / ("" if args.variant == "original" else args.variant) / RUN
    with package.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if (
        f"{digest}  {RUN}"
        not in (package.parent / "SHA256SUMS").read_text().splitlines()
    ):
        raise RuntimeError("Package checksum does not match variant manifest")
    record(
        phase="config",
        variant=args.variant,
        serial_writes=args.serial,
        woodpecker_interval=args.wp_interval or "default",
        cpus=cpus,
        client=sorted(os.sched_getaffinity(0)),
        image=MILVUS,
        package=digest,
        pymilvus=__version__,
        index=INDEX,
        params=PARAMS,
        n=N,
        d=D,
    )
    with tempfile.TemporaryDirectory(dir=CACHE) as td, ExitStack() as stack:
        work = Path(td)
        endpoints = {}

        def start(k):
            d = work / k
            d.mkdir()
            return (
                local(d, cpus[k], package)
                if k == "local"
                else standalone(d, cpus[k], auto=k == "auto", wp_interval=args.wp_interval)
            )

        with futures.ThreadPoolExecutor(max_workers=3) as pool:
            runners = {k: pool.submit(stack.enter_context, start(k)) for k in cpus}
            x, q, truth = data()
            for k, task in runners.items():
                endpoints[k] = task.result()
        for k, (uri, pids) in endpoints.items():
            with closing(MilvusClient(uri, timeout=20)) as db:
                ver = db.get_server_version()
                assert ver.lstrip("v") == "3.0.8"
            record(phase="ready", target=k, version=ver, idle_mib=rss(pids))
        # Use the same 12 s settling period, measuring the final 8 s at idle.
        time.sleep(4)
        start = time.perf_counter()
        initial = {k: server_cpu(pids) for k, (_, pids) in endpoints.items()}
        time.sleep(8)
        for k, (_, pids) in endpoints.items():
            cpu = (server_cpu(pids) - initial[k]) / (time.perf_counter() - start)
            record(
                phase="idle",
                target=k,
                server_cores=round(cpu, 4),
                rss_mib=rss(pids),
                **(local_memory(pids[0]) if k == "local" else {}),
            )
        if args.serial:
            for k in ("local", "auto", "woodpecker"):
                ingest(k, *endpoints[k], x, serial=True)
        with futures.ThreadPoolExecutor(max_workers=3) as pool:
            if args.serial:
                jobs = [pool.submit(build_index, k, *endpoints[k]) for k in cpus]
            else:
                jobs = [pool.submit(ingest, k, *endpoints[k], x) for k in cpus]
            for job in jobs:
                job.result()
        tiny = x[:32].copy()
        del x
        compare(endpoints, q, truth, work, record, rss)
        pid = endpoints["local"][1][0]
        record(
            phase="after_search",
            target="local",
            rss_mib=rss([pid]),
            **local_memory(pid),
        )
        if args.serial:
            for k in ("local", "auto", "woodpecker"):
                single_insert(k, endpoints[k][0], tiny)


if __name__ == "__main__":
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    main()
