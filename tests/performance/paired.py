"""Run two Linux x86-64 trials of the published package, optionally with Standalone."""

import argparse
import contextlib
import ctypes
import hashlib
import json
import os
import platform
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from time import perf_counter as clock

root = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(root / "tests/performance"), str(root / "tests/sdk")]
import benchmark as b  # noqa: E402
import targets  # noqa: E402

lock = json.loads((root / "build/compact/lock.json").read_text())
cpu_ticks = os.sysconf("SC_CLK_TCK")
page_bytes = os.sysconf("SC_PAGE_SIZE")


def dump(dest, name, data):
    with (dest / name).open("x") as f:
        json.dump(data, f, indent=2, allow_nan=False)


def event(*msg):
    print(time.strftime("%H:%M:%S"), *msg, flush=True)


def docker(*args, source=None, timeout=180):
    result = subprocess.run(
        ["docker", *args], input=source, capture_output=True, timeout=timeout, text=True
    )
    if result.returncode:
        raise RuntimeError(("docker", args[:2], result.returncode))
    return result.stdout.strip()


def sample(processes):
    data = {}
    for name, pids in processes.items():
        ticks = rss = 0
        ids = []
        for pid in pids:
            proc = Path("/proc") / str(pid)
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            ids.append((pid, int(fields[19])))
            ticks += int(fields[11]) + int(fields[12])
            rss += int((proc / "statm").read_text().split()[1]) * page_bytes
        data[name] = dict(cpu=ticks / cpu_ticks, rss=rss, ids=ids)
    return data


def idle(get_pids):
    start = clock()
    time.sleep(30)
    before = sample(get_pids())
    anchor = clock()
    time.sleep(30)
    after = sample(get_pids())
    end = clock()
    result = {}
    for name, item in before.items():
        last = after[name]
        assert sorted(item["ids"]) == sorted(last["ids"])
        result[name] = dict(
            cpu_pct=100 * (last["cpu"] - item["cpu"]) / (end - anchor),
            rss_mib=last["rss"] / 2**20,
            rss30_mib=item["rss"] / 2**20,
            processes=len(item["ids"]),
        )
    return dict(
        settle_s=anchor - start,
        interval_s=end - anchor,
        components=result,
        cpu_pct=sum(v["cpu_pct"] for v in result.values()),
        rss_mib=sum(v["rss_mib"] for v in result.values()),
        rss30_mib=sum(v["rss30_mib"] for v in result.values()),
    )


@contextlib.contextmanager
def local(d, record, package):
    exe = d / "milvus"
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = dict(
        HOME=str(d),
        TMPDIR=str(d),
        PATH=os.defpath,
        MILVUS_LOCAL_HOME=str(d / "instance"),
        MILVUS_LOCAL_PORT=str(port),
    )

    def call(*args):
        r = subprocess.run(
            [exe, *args, "--json"],
            env=env,
            cwd=d,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if r.returncode:
            raise RuntimeError(("CLI", args, json.loads(r.stdout).get("code")))
        return json.loads(r.stdout)

    start = clock()
    subprocess.run([package, exe], env=env, cwd=d, check=True, timeout=180)
    record["extract_s"] = clock() - start
    assert (
        exe.stat().st_size == lock["expanded_bytes"]
        and b.sha(exe) == lock["expanded_digest"]
    )
    pid = None
    try:
        start = clock()
        info = call()
        record["launch_s"] = clock() - start
        pid = info["pid"]
        assert info["local_version"] == "3.0.8-local.3" and info["ready"]
        assert (
            info["uri"] == f"http://127.0.0.1:{port}"
            and Path(info["data"]) == d / "instance/data"
        )
        yield info["uri"], lambda: {"local": [pid]}
    finally:
        assert call("stop")["status"] == "stopped"
        if pid is not None:
            assert os.waitpid(pid, 0) == (pid, 0)
        assert call("status")["status"] == "stopped"


@contextlib.contextmanager
def compose(d):
    project = "ml-paired-" + secrets.token_hex(10)
    entry, services = targets.services(
        "key" + secrets.token_hex(6), secrets.token_hex(20)
    )
    assert set(services) == {"standalone", "etcd", "minio"}
    engine = services[entry]
    for option in ("MQ_TYPE", "WOODPECKER_STORAGE_TYPE"):
        del engine["environment"][option]
    # Match Local's pool settings. Do not independently limit the engine to the
    # SDK test fixture's 2 CPUs / 4 GiB. The same host resources are available to both.
    del engine["cpus"], engine["mem_limit"]
    engine["environment"].update(
        GOMAXPROCS="3",
        OMP_NUM_THREADS="2",
        OPENBLAS_NUM_THREADS="1",
        AWS_EC2_METADATA_DISABLED="true",
    )
    services["minio"]["environment"]["MINIO_UPDATE"] = "off"
    assert all(
        not v.get("volumes")
        and all(x.startswith("127.0.0.1::") for x in v.get("ports", []))
        for v in services.values()
    )
    spec = json.dumps(dict(services=services))

    def cli(*args):
        return docker(
            "compose",
            "--project-name",
            project,
            "--project-directory",
            str(d),
            "-f",
            "-",
            *args,
            source=spec,
        )

    def owned():
        return docker(
            "ps", "-aq", "--filter", "label=com.docker.compose.project=" + project
        )

    assert not owned()
    try:
        cli("up", "-d", "--pull", "never", "--no-build")
        endpoint = cli("port", entry, "19530")
        assert endpoint.startswith("127.0.0.1:")
        uri = "http://" + endpoint
        for _ in range(90):
            try:
                assert targets.post(uri, "collections/list", timeout=2) == []
                break
            except (OSError, RuntimeError):
                time.sleep(1)
        else:
            raise TimeoutError("Compose standalone readiness")
        assert "[configKey=mqtype] [value=rocksmq]" in cli("logs", "--no-color", entry)
        ids = {name: cli("ps", "-q", name) for name in services}
        assert len(owned().splitlines()) == 3
        for key, ct in ids.items():
            assert (
                ct
                and docker("inspect", "--format", "{{.Config.Image}}", ct)
                == services[key]["image"]
            )

        def pids():
            groups = {}
            for name, ct in ids.items():
                fields = docker("top", ct, "-eo", "pid").splitlines()
                assert fields[0].strip() == "PID" and len(fields) > 1
                groups[name] = [int(pid.strip()) for pid in fields[1:]]
            return groups

        yield uri, pids
    finally:
        cli("down", "--volumes", "--timeout", "20")
        assert not owned()


def run(name, run_id, base, queries, truth, digest, package, dest):
    record = dict(engine=name, round=run_id, vector_digest=digest)
    with tempfile.TemporaryDirectory(prefix="ml-paired-", dir=dest) as tmp:
        d = Path(tmp)
        fixture = local(d, record, package) if name == "local" else compose(d)
        with fixture as (uri, pids):
            client = b.MilvusClient(uri=uri, timeout=30)
            assert client.list_collections(timeout=30) == []
            record["core"] = client.get_server_version()
            assert record["core"] == "3.0.8"
            client.close()
            event(run_id, name, "empty idle")
            record["empty_idle"] = idle(pids)
            event(run_id, name, "workload")
            client = b.MilvusClient(uri=uri, timeout=30)
            try:
                record["write"] = b.write(client, base, True)
                start = clock()
                client.load_collection(b.COL, timeout=120)
                record["load_s"] = clock() - start
                assert b.verify_index(client)
                record.update(b.read(client, base, queries, truth, True))
                assert b.scan(client, base) == digest
                record["all_rows_match"] = True
                record["post_scan_rss_mib"] = (
                    sum(x["rss"] for x in sample(pids()).values()) / 2**20
                )
            finally:
                client.close()
    record["fresh_cleanup"] = True
    dump(dest, f"{run_id}-{name}.json", record)
    event(
        run_id, name, "PASS", round(record["search"]["qps"], 1), record["recall_at_10"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "package", type=Path, help="Verified v3.0.8-local.3 Linux amd64 .run file"
    )
    parser.add_argument("output", type=Path, help="A new output directory")
    parser.add_argument(
        "--local-only", action="store_true",
        help="Run only the Local trials. Docker is not required.",
    )
    args = parser.parse_args()
    package = args.package.resolve()
    dest = args.output.resolve()
    if not __debug__:
        raise RuntimeError("Run without -O to enable validation")
    os.umask(0o077)
    if ctypes.CDLL(None).prctl(36, 1, 0, 0, 0):
        raise RuntimeError("This benchmark requires Linux child subreaper support.")
    assert b.__file__ == str(root / "tests/performance/benchmark.py")
    assert b.N == 10000 and b.DIM == 384 and b.K == 10
    package_bytes = package.stat().st_size
    package_sha = b.sha(package)
    installers = (root / "release/linux-installers.sha256").read_text().splitlines()
    if f"{package_sha}  milvus-amd64.run" not in installers:
        # Older archives have a different wrapper around the same executable.
        assert package_bytes == lock["archive_bytes"]
        assert package_sha == lock["archive_digest"]
    deployments = [("local",), ("local",)]
    docker_env = {}
    if not args.local_only:
        assert not os.environ.get("DOCKER_HOST")
        assert docker(
            "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
        ).startswith("unix://")
        deployments = [("local", "standalone"), ("standalone", "local")]
        docker_env = dict(
            docker=docker("version", "-f", "{{.Server.Version}}"),
            compose=docker("compose", "version", "--short"),
            images={
                x: docker("image", "inspect", "--format", "{{.Id}}", x)
                for x in [targets.MILVUS, targets.ETCD, targets.MINIO]
            },
        )
    dest.mkdir(mode=0o700)
    data = dict(
        bytes=package_bytes,
        sha256=package_sha,
        raw=lock["expanded_bytes"],
        engine=lock["expanded_digest"],
    )
    base, queries, truth = b.dataset()
    digest = hashlib.sha256(base.tobytes()).hexdigest()
    dump(
        dest,
        "environment.json",
        dict(
            artifacts=data,
            cpu=next(
                line.split(":")[-1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            logical_cpus=len(os.sched_getaffinity(0)),
            kernel=platform.release(),
            python=platform.python_version(),
            paired_sha256=b.sha(Path(__file__)),
            **docker_env,
            pymilvus=b.pymilvus.__version__,
            numpy=b.np.__version__,
            vector_digest=digest,
            workload_sha256=b.sha(Path(b.__file__)),
            fixture_sha256=b.sha(Path(targets.__file__)),
        ),
    )
    for round_id, engines in enumerate(deployments, 1):
        for name in engines:
            event(round_id, name, "starting")
            run(name, round_id, base, queries, truth, digest, package, dest)
    event("Finished")


if __name__ == "__main__":
    main()
