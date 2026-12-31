"""Check native snapshot export and Parquet round trips in a temporary test instance."""

import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from pymilvus import MilvusClient
from pymilvus.bulk_writer import (
    BulkFileType,
    LocalBulkWriter,
    bulk_import,
    get_import_progress,
)

from suite import (
    AUTO,
    NOTES,
    SNAPSHOT,
    create,
    post,
    rows,
    schema,
    verify,
    verify_notes,
)
from targets import BUCKET

CACHE = Path(__file__).resolve().parents[2] / ".cache/testsdk"


def read_object(store, key):
    response = store.get_object(BUCKET, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def export(uri, source):
    db = MilvusClient(uri, timeout=40)
    try:
        verify(db, uri)
        data = rows(db, NOTES)
        autos = rows(db, AUTO)
        if SNAPSHOT not in db.list_snapshots(NOTES):
            db.create_snapshot(SNAPSHOT, NOTES, timeout=60)
        job = post(
            uri,
            "jobs/snapshot/export",
            collectionName=NOTES,
            snapshotName=SNAPSHOT,
            targetS3Path=f"s3://{BUCKET}/sdk_exports",
        )
        for _ in range(120):
            status = post(uri, "jobs/snapshot/export/describe", jobId=str(job["jobId"]))
            if status["state"].endswith("Completed"):
                break
            if status["state"].endswith("Failed"):
                raise RuntimeError(status)
            time.sleep(1)
        else:
            raise TimeoutError(status)
        assert status["totalFiles"] == status["copiedFiles"] > 0
        # Keep every object under the export ID, including its top-level metadata.
        output = urlsplit(status["snapshotMetadataURI"])
        root = f"/{BUCKET}/"
        assert output.path.startswith(root + "sdk_exports/exports/")
        metadata = output.path[len(root) :]
        prefix = "/".join(metadata.split("/")[:3]) + "/"
        bundle = {
            obj.object_name: read_object(source, obj.object_name)
            for obj in source.list_objects(BUCKET, prefix=prefix, recursive=True)
        }
        assert metadata in bundle and any("/manifests/" in key for key in bundle)
        print(
            "Snapshot export",
            len(bundle),
            "objects,",
            sum(map(len, bundle.values())),
            "bytes",
        )
        return data, autos, bundle, metadata
    finally:
        db.close()


def parquet_transfer(uri, store, db, expected):
    name = "test_parquet"
    create(db, name)
    db.release_collection(name, timeout=40)
    with tempfile.TemporaryDirectory(dir=CACHE) as out:
        writer = LocalBulkWriter(
            schema=schema(), local_path=out, file_type=BulkFileType.PARQUET
        )
        for row in expected:
            writer.append_row(row)
        writer.commit()
        (file,) = Path(out).rglob("*.parquet")
        key = "sdk_imports/" + file.name
        store.fput_object(BUCKET, key, str(file))
        job = bulk_import(url=uri, collection_name=name, files=[[key]]).json()
        assert job["code"] == 0, job
        for _ in range(120):
            status = get_import_progress(url=uri, job_id=job["data"]["jobId"]).json()
            assert status["code"] == 0, status
            state = status["data"]["state"]
            if state.endswith("Completed"):
                break
            if "Fail" in state:
                raise RuntimeError(status)
            time.sleep(1)
        else:
            raise TimeoutError(status)
    verify_notes(db, name)
    assert rows(db, name) == expected
    print("BulkWriter Parquet round trip passed")


def bulk_fixture():
    import json
    import os
    from contextlib import closing
    from minio import Minio

    home = Path(os.environ["MILVUS_LOCAL_HOME"])
    settings = json.loads((home / "data/instance.json").read_text())
    uri = os.environ["MILVUS_URI"]
    if (not __debug__ or os.environ.get("TEST_ONLY") != "yes"
            or uri != f"http://127.0.0.1:{settings['port']}"):
        raise RuntimeError("Expected the private loopback test fixture")
    source = Minio(
        "127.0.0.1:" + str(int(settings["s3_port"])),
        access_key=settings["access_key"], secret_key=settings["secret_key"],
        secure=False, region="us-east-1",
    )
    with closing(MilvusClient(uri, timeout=40)) as db:
        verify(db, uri)
        parquet_transfer(uri, source, db, rows(db, NOTES))


if __name__ == "__main__":
    bulk_fixture()
