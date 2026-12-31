"""Round trip an offline archive through an independent Milvus 3.0.8 Standalone."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

from pymilvus import MilvusClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/sdk"))
import suite  # noqa: E402
import targets  # noqa: E402

TOOL = ROOT / ".cache/backup-tool/milvus-backup"
LOCAL = ROOT / "out/milvus.run"
HOST = "127.0.0.1"


def command(work, config, *args):
    path = work / "cli.yaml"
    path.write_text(json.dumps(config))
    try:
        p = subprocess.run(
            [TOOL, "--config", path, *args],
            cwd=work,
            capture_output=True,
            text=True,
            timeout=240,
        )
    finally:
        path.unlink()
    print("milvus-backup", *args, "exit", p.returncode, flush=True)
    if p.returncode:
        # Do not print SDK/CLI errors containing storage URLs or credentials.
        for msg in (
            "context deadline exceeded",
            "l0 import is disabled",
            "milvus snapshots do not support local storage",
            "collection already exists",
        ):
            if msg in p.stderr:
                print("Failure", msg)
        raise RuntimeError("milvus-backup command failed")


def config(port, storage, backup, management=None):
    deploy = dict(grpc=dict(address=HOST, port=port), storage=storage)
    if management:
        deploy.update(management=dict(endpoint=f"http://{HOST}:{management}"))
    return dict(
        configVersion="v2",
        milvus=deploy,
        backup=dict(storage=backup, pauseGC=bool(management)),
        restore=dict(concurrency=dict(collections=1)),
        transfer=dict(mode="streaming", concurrency=4),
        log=dict(level="warn", console=True, file=dict(path="")),
    )


def s3(port, bucket, key, secret):
    return dict(
        provider="minio",
        address=HOST,
        port=port,
        bucketName=bucket,
        rootPath="files",
        useSSL=False,
        region="us-east-1",
        auth=dict(type="static", accessKeyID=key, secretAccessKey=secret),
    )


def disk(work):
    return dict(provider="local", rootPath=str(work / "disk"))


def stage(work, store, bucket, name):
    prefix = f"backup/{name}/"
    assert not list(store.list_objects(bucket, prefix=prefix, recursive=True))
    root = work / "snapshots" / name
    assert (root / "meta/full_meta.json").is_file()
    count = 0
    for file in sorted(p for p in root.rglob("*") if p.is_file()):
        key = prefix + file.relative_to(root).as_posix()
        store.fput_object(bucket, key, str(file))
        obj = store.get_object(bucket, key)
        try:
            assert (
                hashlib.sha256(obj.read()).digest()
                == hashlib.sha256(file.read_bytes()).digest()
            )
        finally:
            obj.close()
            obj.release_conn()
        count += 1
    print("Transferred", count, "snapshot objects to a new bucket, SHA-256 matched")


def verify(db, suffix, autos):
    suite.verify_notes(db, suite.NOTES + suffix)
    name = suite.AUTO + suffix
    db.load_collection(name, timeout=90)
    assert db.describe_collection(name)["auto_id"]

    def rows():
        values = db.query(
            name,
            filter="id >= 0",
            output_fields=["id", "label", "vector"],
            consistency_level="Strong",
        )
        return sorted(
            [
                dict(
                    id=int(v["id"]),
                    label=v["label"],
                    vector=list(map(float, v["vector"])),
                )
                for v in values
            ],
            key=lambda row: row["id"],
        )

    assert rows() == autos
    db.insert(name, [dict(label="green", vector=[0.0, 0.0, 1.0, 0.0])])
    check = rows()
    assert len(check) == len({r["id"] for r in check}) == 3 and all(
        a in check for a in autos
    )
    print("AutoIDs retained exactly and new AutoID unique")


def restore(work):
    targets.BUCKET = "a-bucket"
    assert not (work / "local/run/process.json").exists()
    autos = json.loads((work / "ids.json").read_text())
    failures = []
    with targets.target() as (uri, store), closing(MilvusClient(uri, timeout=60)) as db:
        assert db.list_collections() == []
        cr = store._provider.retrieve()
        dest = s3(
            store._base_url._url.port, targets.BUCKET, cr.access_key, cr.secret_key
        )
        port = urlsplit(uri).port
        snap = json.loads((work / "snapshots/receipt.json").read_text())["name"]
        folded = json.loads((work / "disk/receipt.json").read_text())["name"]
        stage(work, store, targets.BUCKET, snap)
        strategies = ["merged_seg", "restore_snap"]
        if "--all" in sys.argv:
            strategies.extend(["import_snap", "per_seg"])
        for strategy in strategies:
            snapshot = strategy.endswith("snap")
            cfg = config(
                port, dest, dict(dest, rootPath="backup") if snapshot else disk(work)
            )
            name = snap if snapshot else folded
            suffix = "_" + strategy
            extra = [] if strategy == "restore_snap" else ["--rebuild_index"]
            if strategy == "import_snap":
                extra.extend(["--snapshot_source", "own_bucket"])
            try:
                command(
                    work,
                    cfg,
                    "restore",
                    "-n",
                    name,
                    "--strategy",
                    strategy,
                    "--suffix",
                    suffix,
                    *extra,
                )
                verify(db, suffix, autos)
                print(strategy, "PASS")
            except Exception as e:
                print(strategy, "FAIL", type(e).__name__)
                failures.append(strategy)
    if failures:
        raise RuntimeError(failures)
    print("Standalone offline archive restore PASS")


def create(work):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    home = work / "local"
    cli = work / "bin/milvus"
    env = dict(
        os.environ,
        MILVUS_LOCAL_HOME=str(home),
        MILVUS_LOCAL_BIN_DIR=str(cli.parent),
        MILVUS_LOCAL_PORT=str(port),
        TMPDIR=str(work),
    )
    try:
        cli.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        subprocess.run([LOCAL, cli], env=env, cwd=work, check=True, timeout=220)
        info = json.loads(
            subprocess.check_output(
                [cli, "--json"], env=env, cwd=work, timeout=220
            )
        )
        assert (
            info["uri"] == f"http://{HOST}:{port}"
            and info["ready"]
            and info["version"] == "3.0.8"
        )
        with closing(MilvusClient(info["uri"], timeout=60)) as db:
            suite.write(db, info["uri"])
            (work / "ids.json").write_text(json.dumps(suite.rows(db, suite.AUTO)))
        settings = json.loads((home / "data/instance.json").read_text())
        for fmt, folder in [("snapshot", "snapshots"), ("binlog", "disk")]:
            destination = work / folder
            result = json.loads(
                subprocess.check_output(
                    [
                        sys.executable,
                        "-B",
                        ROOT / "migration/official_backup.py",
                        destination,
                        "--format",
                        fmt,
                    ],
                    env=env,
                    cwd=work,
                    timeout=180,
                )
            )
            receipt = json.loads((destination / "receipt.json").read_text())
            assert result["format"] == fmt and result["collections"] == 2
            assert result["files"] == len(receipt["sha256"]) > 0
            for file, value in receipt["sha256"].items():
                data = (destination / file).read_bytes()
                assert hashlib.sha256(data).hexdigest() == value
                assert all(
                    settings[k].encode() not in data
                    for k in ("access_key", "secret_key")
                )
            print(fmt, "archive verified", result["files"], "files")
    finally:
        if cli.exists():
            subprocess.run([cli, "stop"], check=True, timeout=110, cwd=work, env=env)
    for p in (port, settings["s3_port"]):
        with socket.socket() as sock:
            assert sock.connect_ex((HOST, p)) != 0
    print("Confirmed source Milvus and S3 are offline")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="portable-", dir=ROOT / ".cache") as temp:
        work = Path(temp)
        create(work)
        restore(work)
