"""Docker Compose Standalone or a dedicated, loopback-forwarded Operator cluster."""

import json
import os
import secrets
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from minio import Minio

from suite import post

MILVUS = "milvusdb/milvus:v3.0.8"
ETCD = "quay.io/coreos/etcd:v3.5.25"
MINIO = "milvusdb/minio:RELEASE.2024-12-18T13-15-44Z"
BUCKET = "milvus-local"


def services(key, secret):
    services = {
        "etcd": {
            "image": ETCD,
            "command": [
                "etcd",
                "--advertise-client-urls=http://etcd:2379",
                "--listen-client-urls=http://0.0.0.0:2379",
                "--data-dir=/etcd",
            ],
            "environment": {
                "ETCD_AUTO_COMPACTION_MODE": "revision",
                "ETCD_AUTO_COMPACTION_RETENTION": "1000",
                "ETCD_QUOTA_BACKEND_BYTES": "4294967296",
                "ETCD_SNAPSHOT_COUNT": "50000",
            },
        },
        "minio": {
            "image": MINIO,
            "environment": {"MINIO_ROOT_USER": key, "MINIO_ROOT_PASSWORD": secret},
            "command": ["minio", "server", "/data"],
            "ports": ["127.0.0.1::9000"],
        },
    }
    entry = "standalone"
    services[entry] = {
        "image": MILVUS,
        "depends_on": ["etcd", "minio"],
        "environment": {
            "ETCD_ENDPOINTS": "etcd:2379",
            "MINIO_ADDRESS": "minio:9000",
            "MINIO_REGION": "us-east-1",
            "MINIO_ACCESS_KEY_ID": key,
            "MINIO_SECRET_ACCESS_KEY": secret,
            "MINIO_BUCKET_NAME": BUCKET,
            "MQ_TYPE": "woodpecker",
            "WOODPECKER_STORAGE_TYPE": "minio",
            "LOG_LEVEL": "warn",
            "GOMAXPROCS": "2",
            "OMP_NUM_THREADS": "2",
            "DEPLOY_MODE": "STANDALONE",
        },
        "command": ["milvus", "run", entry],
        "cpus": 2,
        "mem_limit": "4g",
    }
    services[entry]["ports"] = ["127.0.0.1::19530"]
    return entry, services


@contextmanager
def target(distributed=False, *, default_mq=False):
    if distributed and default_mq:
        raise ValueError("default_mq is a Compose-only control")
    if distributed:
        # The legacy raw snapshot fixture embeds the source bucket in its
        # manifest. The main CLI tests also cover a different target bucket.
        if os.environ.get("MILVUS_TEST_OPERATOR_BUCKET") != BUCKET:
            raise RuntimeError(
                "Provide an isolated .cache/oper/target.json fixture and set "
                f"MILVUS_TEST_OPERATOR_BUCKET={BUCKET} for the distributed test"
            )
        path = Path(__file__).resolve().parents[2] / ".cache/oper/target.json"
        data = json.loads(path.read_text())
        for endpoint in ("uri", "storage"):
            u = urlsplit(data[endpoint])
            if not u.port or data[endpoint] != f"http://127.0.0.1:{u.port}":
                raise RuntimeError("Expected loopback kubectl port-forward")
        if data["bucket"] != BUCKET or data["root"] != "files":
            raise RuntimeError(
                "Expected an isolated Operator fixture with the source bucket name"
            )
        store = Minio(
            urlsplit(data["storage"]).netloc,
            access_key=data["access"],
            secret_key=data["secret"],
            secure=False,
            region="us-east-1",
        )
        if not store.bucket_exists(BUCKET) or post(data["uri"], "collections/list"):
            raise RuntimeError("Expected an empty Operator fixture")
        print("Using Milvus Operator cluster")
        yield data["uri"], store
        return
    if os.environ.get("DOCKER_HOST") or not subprocess.check_output(
        ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
        text=True,
    ).strip().startswith("unix://"):
        raise RuntimeError("Use a local Docker context with a Unix socket")
    project = "milvus-local-sdk-" + secrets.token_hex(8)
    key = "sdk" + secrets.token_hex(5)
    secret = secrets.token_hex(20)
    entry, spec = services(key, secret)
    if default_mq:
        # Verify migration into the plain Standalone backend as well as the
        # Woodpecker-backed fixture used by the daily smoke test.
        for option in ("MQ_TYPE", "WOODPECKER_STORAGE_TYPE"):
            del spec[entry]["environment"][option]

    def compose(*args):
        return subprocess.check_output(
            ["docker", "compose", "--project-name", project, "-f", "-", *args],
            input=json.dumps({"services": spec}),
            text=True,
            timeout=150,
        ).strip()

    def address(service, port):
        addr = compose("port", service, str(port))
        if not addr.startswith("127.0.0.1:"):
            raise ValueError("unexpected host binding")
        return addr

    try:
        compose("up", "-d", "--pull", "never", "--no-build")
        uri = "http://" + address(entry, 19530)
        for _ in range(90):
            try:
                assert post(uri, "collections/list", timeout=2) == []
                break
            except (OSError, RuntimeError):
                time.sleep(1)
        else:
            raise TimeoutError("Milvus did not become ready")
        store = Minio(
            address("minio", 9000),
            access_key=key,
            secret_key=secret,
            secure=False,
            region="us-east-1",
        )
        assert store.bucket_exists(BUCKET), "unexpected storage bucket"
        if default_mq:
            logs = compose("logs", "--no-color", entry)
            if "[configKey=mqtype] [value=rocksmq]" not in logs:
                raise RuntimeError("Could not confirm the default RocksMQ backend")
            print("Confirmed default RocksMQ in a fresh Compose Standalone")
        print("Compose ready", list(spec))
        yield uri, store
    finally:
        compose("down", "--volumes", "--timeout", "20")
