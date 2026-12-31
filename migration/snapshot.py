"""Optional Milvus Local 3.0.8 snapshot transfer for trusted loopback deployments."""

import argparse
import hashlib
from http.client import HTTPConnection
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.parse import urlsplit

from minio import Minio
from pymilvus import MilvusClient

VERSION = "3.0.8"
BUCKET = "milvus-local"


class TransferError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise TransferError(message)


def endpoint(port):
    require(0 < int(port) < 65536, "Invalid local port")
    return "127.0.0.1:" + str(int(port))


def post(host, operation, **payload):
    conn = HTTPConnection(host, timeout=90)
    try:
        conn.request(
            "POST",
            "/v2/vectordb/jobs/snapshot/" + operation,
            json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        result = json.loads(response.read())
        require(
            response.status == 200 and result.get("code") == 0,
            f"{operation} failed, code {result.get('code')}",
        )
        return result["data"]
    finally:
        conn.close()


def stream(source, target=None):
    digest = hashlib.sha256()
    size = 0
    while chunk := source.read(1024 * 1024):
        if target:
            target.write(chunk)
        digest.update(chunk)
        size += len(chunk)
    return size, digest.hexdigest()


def download(store, key, target=None):
    response = store.get_object(BUCKET, key)
    try:
        return stream(response, target)
    finally:
        response.close()
        response.release_conn()


def poll(check):
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        state, result = check()
        if state.endswith("Completed"):
            return result
        require(not state.endswith(("Failed", "Canceled")), "Snapshot job failed")
        time.sleep(1)
    raise TransferError("Snapshot job timed out, check job state before retrying")


def export(args, db, host, store):
    require(db.has_collection(args.collection), "Unknown source collection")
    try:
        args.bundle.mkdir(mode=0o700)
    except FileExistsError:
        raise TransferError("Bundle directory exists") from None
    name = "local_" + secrets.token_hex(16)
    db.flush(args.collection, timeout=120)
    db.create_snapshot(name, args.collection, timeout=120)
    print("Source snapshot", name, flush=True)
    job = post(
        host,
        "export",
        collectionName=args.collection,
        snapshotName=name,
        targetS3Path=f"s3://{BUCKET}/{name}",
    )

    print("Export job", job["jobId"], flush=True)

    def check():
        info = post(host, "export/describe", jobId=str(job["jobId"]))
        return info["state"], info

    status = poll(check)
    require(status["totalFiles"] == status["copiedFiles"] > 0, "Incomplete export")
    path = urlsplit(status["snapshotMetadataURI"]).path
    require(
        path.startswith(f"/{BUCKET}/{name}/exports/"), "Unexpected snapshot location"
    )
    metadata = path[len(BUCKET) + 2 :]
    prefix = "/".join(metadata.split("/")[:3]) + "/"
    files = []
    for obj in store.list_objects(BUCKET, prefix=prefix, recursive=True):
        require(obj.size <= 5 * 1024**3, "Object exceeds single PUT limit")
        with (args.bundle / str(len(files))).open("xb") as output:
            size, digest = download(store, obj.object_name, output)
        require(size == obj.size, "Short object read")
        files.append([obj.object_name, size, digest])
    verify_metadata(args.bundle, files, metadata)
    data = json.dumps(
        dict(version=VERSION, bucket=BUCKET, metadata=metadata, files=files)
    ).encode()
    (args.bundle / "manifest.json").write_bytes(data)
    (args.bundle / "SHA256").write_text(hashlib.sha256(data).hexdigest())
    print("Exported", len(files), "objects,", sum(f[1] for f in files), "bytes")


def verify_metadata(directory, files, metadata):
    keys = [f[0] for f in files]
    require(metadata in keys, "Missing metadata")
    snapshot = json.loads((directory / str(keys.index(metadata))).read_bytes())
    require(
        set(snapshot.get("manifest_list") or []).issubset(keys),
        "Missing snapshot manifests",
    )


def validated(directory):
    raw = (directory / "manifest.json").read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == (directory / "SHA256").read_text(),
        "Bad manifest digest",
    )
    data = json.loads(raw)
    require(
        data["version"] == VERSION and data["bucket"] == BUCKET, "Incompatible bundle"
    )
    metadata = data["metadata"]
    prefix = "/".join(metadata.split("/")[:3]) + "/"
    require(
        re.fullmatch(r"local_[0-9a-f]{32}/exports/[A-Za-z0-9_-]+/", prefix),
        "Invalid prefix",
    )
    keys = set()
    for i, (key, size, digest) in enumerate(data["files"]):
        require(
            key.startswith(prefix)
            and key not in keys
            and not {"", ".", ".."}.intersection(key.split("/")),
            "Invalid object key",
        )
        require(0 <= size <= 5 * 1024**3, "Object exceeds single PUT limit")
        keys.add(key)
        path = directory / str(i)
        require(path.is_file() and not path.is_symlink(), "Missing object")
        with path.open("rb") as source:
            require(stream(source) == (size, digest), "Bad object digest")
    verify_metadata(directory, data["files"], metadata)
    return data, prefix


def upload(store, address, key, path, size):
    # Single conditional PUT streams from disk and prevents concurrent overwrites.
    url = urlsplit(store.presigned_put_object(BUCKET, key))
    require(url.netloc == address, "Unexpected S3 address")
    conn = HTTPConnection(address, timeout=300)
    try:
        with path.open("rb") as source:
            conn.request(
                "PUT",
                url.path + "?" + url.query,
                source,
                {"Content-Length": str(size), "If-None-Match": "*"},
            )
        require(conn.getresponse().status == 200, "Conditional object upload failed")
    finally:
        conn.close()


def restore(args, db, host, store):
    data, prefix = validated(args.bundle)
    require(not db.has_collection(args.collection), "Target collection exists")
    require(
        not next(store.list_objects(BUCKET, prefix=prefix, recursive=True), None),
        "Target export prefix exists",
    )
    for i, (key, size, digest) in enumerate(data["files"]):
        upload(store, endpoint(args.s3_port), key, args.bundle / str(i), size)
        require(download(store, key) == (size, digest), "Target object mismatch")
    job = post(
        host,
        "restore_external",
        targetCollectionName=args.collection,
        snapshotMetadataURI=f"s3://{BUCKET}/{data['metadata']}",
    )
    print("Restore job", job["jobId"], flush=True)
    poll(
        lambda: (
            db.get_restore_snapshot_state(int(job["jobId"]), timeout=30).state,
            None,
        )
    )
    require(db.has_collection(args.collection), "Missing restored collection")
    print("Restored", args.collection)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True)
    for action in (export, restore):
        p = commands.add_parser(action.__name__)
        p.set_defaults(action=action)
        p.add_argument("collection")
        p.add_argument("bundle", type=Path)
        if action is restore:
            p.add_argument("--port", type=int, required=True)
            p.add_argument("--s3-port", type=int, required=True)
    args = parser.parse_args()
    if args.action is export:
        home = Path(os.getenv("MILVUS_LOCAL_HOME", Path.home() / ".milvus"))
        config = json.loads((home / "data/instance.json").read_text())
        process = json.loads((home / "run/process.json").read_text())
        require(
            config["core"] == VERSION and process["port"] == config["port"],
            "Check Local version and status",
        )
        token = process["token"]
        owner = Path("/proc", str(int(process["pid"])), "environ").read_bytes()
        require(
            len(token) == 32
            and ("MILVUS_LOCAL_OWNER=" + token).encode() in owner.split(b"\0"),
            "Local process changed",
        )
        host, address = endpoint(config["port"]), endpoint(config["s3_port"])
        access, secret = config["access_key"], config["secret_key"]
    else:
        host, address = endpoint(args.port), endpoint(args.s3_port)
        access, secret = (
            os.getenv("TARGET_S3_ACCESS_KEY"),
            os.getenv("TARGET_S3_SECRET_KEY"),
        )
        require(access and secret, "Set TARGET_S3_ACCESS_KEY and TARGET_S3_SECRET_KEY")
    store = Minio(
        address, access_key=access, secret_key=secret, secure=False, region="us-east-1"
    )
    db = MilvusClient("http://" + host, timeout=45)
    try:
        require(
            db.get_server_version().removeprefix("v") == VERSION,
            "Expected Milvus 3.0.8",
        )
        require(store.bucket_exists(BUCKET), "Missing bucket milvus-local")
        args.action(args, db, host, store)
    finally:
        db.close()


if __name__ == "__main__":
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        main()
    except Exception as exc:
        # SDK exceptions can contain request parameters, including credentials.
        msg = str(exc) if isinstance(exc, TransferError) else type(exc).__name__
        print("Transfer stopped:", msg, file=sys.stderr)
        sys.exit(1)
