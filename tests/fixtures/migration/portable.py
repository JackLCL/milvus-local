"""Test-only fixtures for the official Milvus Backup CLI and disposable stores."""

import hashlib
import json
from pathlib import Path
import subprocess

import suite

TOOL = Path(__file__).resolve().parents[3] / ".cache/backup-tool/milvus-backup"
TOOL_SHA = "272c42d4098a83fb6f77bb8d00c586ba1e9d5565a42be285229114c1b1be1677"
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


def export_objects(store, bucket, name, destination):
    prefix = f"backup/{name}/"
    for obj in store.list_objects(bucket, prefix=prefix, recursive=True):
        key = obj.object_name
        rel = key.removeprefix(prefix)
        assert key.startswith(prefix) and all(
            p not in ("", ".", "..") for p in rel.split("/")
        ), "Unexpected object key"
        path = destination / name / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        store.fget_object(bucket, key, str(path))
        assert path.stat().st_size == obj.size, "Incomplete download"
        # Verify the second read against the file without relying on multipart ETags.
        remote = store.get_object(bucket, key)
        try:
            sha = hashlib.sha256()
            for chunk in remote.stream(1 << 20):
                sha.update(chunk)
            with path.open("rb") as local:
                assert sha.digest() == hashlib.file_digest(local, "sha256").digest()
        finally:
            remote.close()
            remote.release_conn()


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
