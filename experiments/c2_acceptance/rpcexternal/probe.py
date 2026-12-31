"""Fresh instance Parquet refresh and pinned V3 manifest update; no external services."""

from contextlib import closing
from io import BytesIO
import json
from pathlib import Path
import re
import sys
import time

import grpc
import pyarrow as pa
import pyarrow.parquet as pq
from pymilvus import MilvusClient, DataType
from pymilvus.client.prepare import Prepare
from pymilvus.grpc_gen import milvus_pb2 as m
from pymilvus.grpc_gen.milvus_pb2_grpc import MilvusServiceStub

from admin.check import private_local, private_compose, targets
from compare import differences
from pair import save

SCOPES = {
    "RefreshExternalCollection": "Parquet with an explicit vector mapping on same-instance temporary S3",
    "GetRefreshExternalCollectionProgress": "Poll the returned job id, check completion, query source data",
    "ListRefreshExternalCollectionJobs": "Verify the completed job belongs to the external collection",
    "BatchUpdateManifest": "Advance a real V3 manifest to an identical-content revision, check snapshot and readback",
}
BUCKET = targets.BUCKET


def external(c, rpc, store, mode, record):
    name = "ParquetProbe"
    endpoint = store._base_url.host if mode == "local" else "minio:9000"
    assert re.fullmatch(r"127\.0\.0\.1:\d+", store._base_url.host)
    prefix = "externalprobe"
    assert not list(store.list_objects(BUCKET, prefix=prefix + "/", recursive=True))
    source = f"minio://{endpoint}/{BUCKET}/{prefix}"
    creds = store._provider.retrieve()
    spec = json.dumps(
        dict(
            format="parquet",
            extfs=dict(
                cloud_provider="minio",
                access_key_id=creds.access_key,
                access_key_value=creds.secret_key,
            ),
        )
    )

    def redact(msg):
        return msg.replace(creds.secret_key, "[secret]").replace(
            creds.access_key, "[access]"
        )[:300]

    rows = list(range(1, 25))
    vectors = [[float(i), 0.0, 1.0, -1.0] for i in rows]
    table = pa.table(
        {
            "id": pa.array(rows, type=pa.int64()),
            "embedding": pa.array(vectors, type=pa.list_(pa.float32(), 4)),
        }
    )
    for part in range(2):
        buf = BytesIO()
        pq.write_table(table.slice(part * 12, 12), buf)
        length = buf.tell()
        buf.seek(0)
        store.put_object(BUCKET, f"{prefix}/part{part}.parquet", buf, length)

    schema = c.create_schema(
        external_source=source, external_spec=spec, enable_dynamic_field=False
    )
    schema.add_field("id", DataType.INT64, external_field="id")
    schema.add_field(
        "embedding", DataType.FLOAT_VECTOR, dim=4, external_field="embedding"
    )
    created = rpc.CreateCollection(
        Prepare.create_collection_request(name, schema), timeout=30
    )
    if created.code:
        print("create", created.code, redact(created.reason))
        record("RefreshExternalCollection", create=created.code, met=False)
        return
    opt = dict(collection_name=name, db_name="default")
    res = rpc.RefreshExternalCollection(
        m.RefreshExternalCollectionRequest(**opt), timeout=30
    )
    record(
        "RefreshExternalCollection",
        code=res.status.code,
        met=res.status.code == 0 and res.job_id > 0,
    )
    if res.status.code or not res.job_id:
        print(redact(res.status.reason))
        return
    for _ in range(150):
        p = rpc.GetRefreshExternalCollectionProgress(
            m.GetRefreshExternalCollectionProgressRequest(job_id=res.job_id), timeout=15
        )
        job = p.job_info
        if p.status.code or job.state in (m.RefreshCompleted, m.RefreshFailed):
            break
        time.sleep(0.5)
    if job.state != m.RefreshCompleted:
        print("state", p.status.code, job.state, job.progress, redact(job.reason))
    complete = (
        p.status.code == 0
        and job.job_id == res.job_id
        and job.state == m.RefreshCompleted
        and job.progress == 100
        and job.collection_name == name
    )
    listing = rpc.ListRefreshExternalCollectionJobs(
        m.ListRefreshExternalCollectionJobsRequest(**opt), timeout=15
    )
    match = [
        j
        for j in listing.jobs
        if j.job_id == res.job_id
        and j.collection_name == name
        and j.state == m.RefreshCompleted
        and j.progress == 100
    ]
    # A returned job may contain a sanitized spec. Do not log the spec or credentials.
    redacted = all(
        creds.secret_key not in j.external_spec for j in [job, *listing.jobs]
    )
    record(
        "ListRefreshExternalCollectionJobs",
        code=listing.status.code,
        matches=len(match),
        secret_redacted=redacted,
        met=listing.status.code == 0 and len(match) == 1 and redacted,
    )
    correct = False
    if complete:
        assert int(c.get_collection_stats(name)["row_count"]) == len(rows)
        idx = c.prepare_index_params()
        idx.add_index("embedding", index_type="AUTOINDEX", metric_type="L2")
        c.create_index(name, idx, timeout=40)
        c.load_collection(name, timeout=40)
        correct = read(c, name) == list(zip(rows, vectors))
    record(
        "GetRefreshExternalCollectionProgress",
        code=p.status.code,
        progress=job.progress,
        state=m.RefreshExternalCollectionState.Name(job.state),
        rows=len(rows),
        rows_match=correct,
        met=complete and correct,
    )
    if complete and correct:
        manifest(c, rpc, store, record, name, list(zip(rows, vectors)))


def read(c, name):
    actual = c.query(
        name,
        filter="id > 0",
        output_fields=["id", "embedding"],
        consistency_level="Strong",
    )
    return sorted((r["id"], list(r["embedding"])) for r in actual)


def get_bytes(store, key):
    obj = store.get_object(BUCKET, key)
    try:
        return obj.read()
    finally:
        obj.close()
        obj.release_conn()


def manifest(c, rpc, store, record, name, expected_rows):
    # Plain inserts in 3.0.8 use V2 by default. Parquet refresh publishes a real
    # V3 manifest, so we can observe the update without changing server flags.
    c.release_collection(name)
    info = rpc.GetPersistentSegmentInfo(
        m.GetPersistentSegmentInfoRequest(dbName="default", collectionName=name),
        timeout=15,
    )
    assert not info.status.code
    (segment,) = info.infos
    assert segment.storage_version == 3 and segment.num_rows == len(expected_rows)
    base = f"files/insert_log/{segment.collectionID}/{segment.partitionID}/{segment.segmentID}"
    snapshots = f"files/snapshots/{segment.collectionID}/metadata/"

    def keys(prefix):
        return {
            f.object_name
            for f in store.list_objects(BUCKET, prefix=prefix, recursive=True)
        }

    def snapshot_version(tag):
        # The public RPC may silently skip a stale version or nonexistent segment.
        # A fresh snapshot records the metadata version actually applied by DataCoord.
        before = keys(snapshots)
        c.create_snapshot(tag, name, timeout=35)
        (key,) = keys(snapshots) - before
        snapshot = json.loads(get_bytes(store, key))
        (entry,) = snapshot["storagev2_manifest_list"]
        assert int(entry["segment_id"]) == segment.segmentID
        descriptor = json.loads(entry["manifest"])
        assert descriptor["base_path"] == base
        return descriptor["ver"]

    old = snapshot_version("before")
    assert old > 0
    current = f"{base}/_metadata/manifest-{old}.avro"
    staged = f"{base}/_metadata/manifest-{old + 1}.avro"
    raw = get_bytes(store, current)
    # Publish a byte-identical new revision only in the disposable fixture.
    # Never replace any pre-existing manifest or change the underlying rows.
    assert raw and staged not in keys(base + "/_metadata/")
    store.put_object(BUCKET, staged, BytesIO(raw), len(raw))
    assert get_bytes(store, staged) == raw

    def update(version):
        item = m.BatchUpdateManifestItem(
            segment_id=segment.segmentID, manifest_version=version
        )
        req = m.BatchUpdateManifestRequest(
            db_name="default",
            collection_name=name,
            field_names=["embedding"],
            items=[item],
        )
        return rpc.BatchUpdateManifest(req, timeout=30).code

    code = update(old + 1)
    applied = snapshot_version("after")
    repeat = update(old + 1)
    stale = update(old)
    retained = snapshot_version("rechecked")
    c.load_collection(name, timeout=45)
    identical = read(c, name) == expected_rows
    record(
        "BatchUpdateManifest",
        code=code,
        repeat=repeat,
        stale=stale,
        before=old,
        after=applied,
        rechecked=retained,
        rows_match=identical,
        met=code == repeat == stale == 0
        and applied == retained == old + 1
        and identical,
    )


if __name__ == "__main__":
    mode, path = sys.argv[1:]
    out = Path(path)
    if mode == "compare":
        left, right = [
            json.loads((out / (s + ".json")).read_text()) for s in ("local", "compose")
        ]
        diff = differences(left, right, set(SCOPES))
        cases = {
            k: dict(scope=v, local=left.get(k), compose=right.get(k))
            for k, v in SCOPES.items()
        }
        review = dict(
            version="3.0.8",
            expected=len(cases),
            matched=len(set(cases) - set(diff)),
            cases=cases,
            diff=diff,
        )
        save(out / "diff.json", diff)
        save(out / "summary.json", review)
        print(
            "rpcexternal",
            review["matched"],
            "/",
            review["expected"],
            "differences",
            sorted(diff),
        )
        sys.exit(int(bool(diff)))
    assert mode in ("local", "compose")
    fixture = private_local(out) if mode == "local" else private_compose()
    data = {}

    def record(k, **row):
        assert k in SCOPES and k not in data
        data[k] = row
        with (out / (mode + ".jsonl")).open("a") as f:
            print(json.dumps(dict(case=k, **row)), file=f)

    with fixture as (uri, store):
        assert uri.startswith("http://127.0.0.1:")
        with (
            closing(MilvusClient(uri, timeout=25)) as c,
            grpc.insecure_channel(uri[7:]) as ch,
        ):
            assert c.get_server_version() == "3.0.8" and not c.list_collections()
            external(c, MilvusServiceStub(ch), store, mode, record)
    save(out / (mode + ".json"), data)
