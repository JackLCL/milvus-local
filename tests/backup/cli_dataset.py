"""Optional full-data check. Uses only temporary, locally generated fixtures."""

import numpy as np
from pymilvus import DataType


ROWS = 16384
DIM = 384
PARTS = (("_default", 0, 4096), ("older", 4096, 8192), ("recent", 8192, ROWS))
UPDATES = frozenset(range(3, ROWS, 128))
DELETES = frozenset(range(5, ROWS, 256))
COL = "hnsw_transfer"
STRONG = {"consistency_level": "Strong", "timeout": 90}


def title(pk, revision):
    return f"文档 {pk} · version {revision}"


def seed(db, vectors):
    schema = db.create_schema(auto_id=False, enable_dynamic_field=True)
    schema.add_field("id", DataType.INT64, is_primary=True)
    schema.add_field("team", DataType.VARCHAR, max_length=32)
    schema.add_field("title", DataType.VARCHAR, max_length=128)
    schema.add_field("vector", DataType.FLOAT_VECTOR, dim=DIM)
    db.create_collection(COL, schema=schema, consistency_level="Strong", timeout=60)

    def row(pk, part, rev):
        return dict(
            id=pk,
            team=part,
            title=title(pk, rev),
            revision=rev,
            vector=vectors[pk].tolist(),
        )

    for part, lo, hi in PARTS:
        if part != "_default":
            db.create_partition(COL, part)
        for start in range(lo, hi, 512):
            rows = [row(pk, part, 0) for pk in range(start, min(hi, start + 512))]
            res = db.insert(COL, rows, partition_name=part, timeout=60)
            assert res["insert_count"] == len(rows)
    db.flush(COL, timeout=120)
    for part, lo, hi in PARTS:
        updates = sorted(k for k in UPDATES if lo <= k < hi)
        vectors[updates] *= -1
        res = db.upsert(
            COL, [row(pk, part, 1) for pk in updates], partition_name=part, timeout=60
        )
        assert res["upsert_count"] == len(updates)
        deletes = sorted(k for k in DELETES if lo <= k < hi)
        db.delete(COL, ids=deletes, partition_name=part, timeout=60)
    db.flush(COL, timeout=120)
    idx = db.prepare_index_params()
    idx.add_index(
        field_name="vector",
        index_type="HNSW",
        metric_type="COSINE",
        params={"M": 16, "efConstruction": 128},
    )
    db.create_index(COL, index_params=idx, timeout=180)
    print(
        f"Seeded {ROWS} x {DIM} float32, {len(UPDATES)} upserts and {len(DELETES)} deletes"
    )


def count(db, name):
    return int(
        db.query(name, filter="", output_fields=["count(*)"], **STRONG)[0]["count(*)"]
    )


def verify(db, name, *, vectors):
    db.load_collection(name, timeout=180)
    info = db.describe_collection(name)
    assert not info["auto_id"] and info["enable_dynamic_field"]
    assert info["consistency_level_name"] == "Strong"
    assert [
        (f["name"], f["type"], f.get("is_primary", False), f["params"])
        for f in info["fields"]
    ] == [
        ("id", DataType.INT64, True, {}),
        ("team", DataType.VARCHAR, False, {"max_length": 32}),
        ("title", DataType.VARCHAR, False, {"max_length": 128}),
        ("vector", DataType.FLOAT_VECTOR, False, {"dim": DIM}),
    ], "Unexpected schema"
    idx = db.describe_index(name, "vector")
    assert (idx["index_type"], idx["metric_type"]) == ("HNSW", "COSINE")
    params = {**idx, **(idx.get("params") or {})}
    assert int(params["M"]) == 16 and int(params["efConstruction"]) == 128
    assert idx["state"] == "Finished"
    assert set(db.list_partitions(name)) == {part for part, _, _ in PARTS}
    assert count(db, name) == ROWS - len(DELETES)
    seen = set()
    for part, lo, hi in PARTS:
        for start in range(lo, hi, 512):
            end = min(hi, start + 512)
            rows = db.query(
                name,
                filter=f"id >= {start} and id < {end}",
                partition_names=[part],
                output_fields=["id", "team", "title", "vector", "revision"],
                **STRONG,
            )
            expected = set(range(start, end)) - DELETES
            assert (
                len(rows) == len(expected) and {int(r["id"]) for r in rows} == expected
            ), (name, part, start)
            for r in rows:
                pk = int(r["id"])
                rev = int(pk in UPDATES)
                assert pk not in seen and r["team"] == part
                assert r["revision"] == rev and r["title"] == title(pk, rev)
                assert (
                    np.asarray(r["vector"], dtype="<f4").tobytes()
                    == vectors[pk].tobytes()
                ), (name, pk)
                seen.add(pk)
        q = lo + 3
        assert q in UPDATES
        result = db.search(
            name,
            data=[vectors[q].tolist()],
            limit=1,
            filter=f'team == "{part}" and revision == 1',
            partition_names=[part],
            search_params={"metric_type": "COSINE", "params": {"ef": 128}},
            **STRONG,
        )
        assert int(result[0][0]["id"]) == q, (name, part, q)
    assert seen == set(range(ROWS)) - DELETES
    print(
        name,
        "verified Strong schema, 3 partitions, HNSW/COSINE, dynamic fields,",
        len(seen),
        "IDs and float32 vectors, 3 filtered top-1 hits",
    )
