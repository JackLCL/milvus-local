"""Black-box tests of the native server via unmodified clients. Use a new database."""

import asyncio
import json
import os
import sys
import time
from http.client import HTTPConnection
from urllib.parse import urlsplit

import numpy as np
from pymilvus import (
    AnnSearchRequest,
    AsyncMilvusClient,
    DataType,
    Function,
    FunctionType,
    MilvusClient,
    RRFRanker,
)

NOTES = "onboard_notes"
AUTO = "onboard_auto_id"
SNAPSHOT = "test_notes_snapshot"
SEED = [
    dict(id=1, team="alpha", title="train", vector=[0.8, 0.6, 0.0, 0.0]),
    dict(id=2, team="beta", title="plane", vector=[1.0, 0.0, 0.0, 0.0]),
    dict(id=3, team="alpha", title="taxi", vector=[0.0, 0.0, 1.0, 0.0]),
]
CURRENT = [*SEED[:2], dict(SEED[2], id=7)]
AUTO_DATA = [
    dict(label="red", vector=[1.0, 0.0, 0.0, 0.0]),
    dict(label="blue", vector=[0.0, 1.0, 0.0, 0.0]),
]


def post(uri, operation, timeout=30, **payload):
    host = urlsplit(uri)
    if host.hostname not in ("127.0.0.1", "localhost"):
        raise ValueError("expected loopback endpoint")
    conn = HTTPConnection(host.hostname, host.port, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/v2/vectordb/" + operation,
            json.dumps(payload),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        result = json.loads(response.read())
        if response.status != 200 or result.get("code") != 0:
            raise RuntimeError((operation, response.status, result))
        return result["data"]
    finally:
        conn.close()


def schema(auto_id=False):
    s = MilvusClient.create_schema(auto_id=auto_id, enable_dynamic_field=False)
    s.add_field("id", DataType.INT64, is_primary=True, auto_id=auto_id)
    if auto_id:
        s.add_field("label", DataType.VARCHAR, max_length=32)
    else:
        s.add_field("team", DataType.VARCHAR, max_length=64)
        s.add_field("title", DataType.VARCHAR, max_length=256)
    s.add_field("vector", DataType.FLOAT_VECTOR, dim=4)
    return s


def create(db, name):
    assert not db.has_collection(name), "use a fresh test database"
    idx = db.prepare_index_params()
    idx.add_index(
        field_name="vector", index_type="FLAT", metric_type="COSINE", params={}
    )
    db.create_collection(
        name,
        schema=schema(name == AUTO),
        index_params=idx,
        consistency_level="Strong",
        timeout=60,
    )
    db.load_collection(name, timeout=60)


def rows(db, name):
    fields = ["label"] if name == AUTO else ["team", "title"]
    result = db.query(
        name,
        filter="id >= 0",
        output_fields=["id", "vector", *fields],
        consistency_level="Strong",
        timeout=30,
    )
    return sorted(
        [
            dict(
                **{k: r[k] for k in fields},
                id=int(r["id"]),
                vector=list(map(float, r["vector"])),
            )
            for r in result
        ],
        key=lambda r: r["id"],
    )


def verify_notes(db, name=NOTES):
    db.load_collection(name, timeout=60)
    info = db.describe_collection(name)
    assert not info["auto_id"] and not info["enable_dynamic_field"], info
    assert info["consistency_level_name"] == "Strong", info
    assert [
        (f["name"], f["type"], f.get("is_primary", False), f["params"])
        for f in info["fields"]
    ] == [
        ("id", DataType.INT64, True, {}),
        ("team", DataType.VARCHAR, False, {"max_length": 64}),
        ("title", DataType.VARCHAR, False, {"max_length": 256}),
        ("vector", DataType.FLOAT_VECTOR, False, {"dim": 4}),
    ], info
    index = db.describe_index(name, "vector")
    assert (index["index_type"], index["metric_type"]) == ("FLAT", "COSINE"), index
    actual = rows(db, name)
    assert len(actual) == len(CURRENT), actual
    for row, want in zip(actual, CURRENT):
        assert all(row[k] == want[k] for k in ("id", "title", "team"))
        np.testing.assert_allclose(row["vector"], want["vector"], atol=1e-6)
    for data, filter_expr, want in [
        (SEED[1]["vector"], "", 2),
        (SEED[1]["vector"], "team == 'alpha'", 1),
        (SEED[2]["vector"], "", 7),
    ]:
        hit = db.search(
            name,
            data=[data],
            anns_field="vector",
            limit=1,
            filter=filter_expr,
            output_fields=["title"],
            consistency_level="Strong",
            timeout=30,
        )[0][0]
        assert int(hit["id"]) == want, hit
        assert hit["entity"]["title"] == next(
            r["title"] for r in CURRENT if r["id"] == want
        )
    print(
        f"{name}: schema, FLAT/COSINE, all fields, PKs 1/2/7, dense + filtered searches passed"
    )


def verify(db, uri):
    verify_notes(db)
    db.load_collection(AUTO, timeout=60)
    auto = rows(db, AUTO)
    assert len(auto) == 2 and len({r["id"] for r in auto}) == 2
    assert all(r["id"] > 2**53 for r in auto)
    assert {r["label"]: r["vector"] for r in auto} == {
        r["label"]: r["vector"] for r in AUTO_DATA
    }
    assert {NOTES, AUTO}.issubset(post(uri, "collections/list"))
    result = post(
        uri,
        "entities/search",
        collectionName=NOTES,
        data=[SEED[1]["vector"]],
        annsField="vector",
        limit=1,
        consistencyLevel="Strong",
    )
    assert int(result[0]["id"]) == 2
    print(f"REST v2 + AutoID passed, IDs {[r['id'] for r in auto]}")


def write(db, uri):
    if db.list_collections() or db.list_aliases()["aliases"]:
        raise RuntimeError("write requires a fresh test database")
    create(db, NOTES)
    db.insert(NOTES, [dict(SEED[0], title="initial"), *SEED[1:]], timeout=30)
    before = rows(db, NOTES)
    assert [r["id"] for r in before] == [1, 2, 3] and before[0]["title"] == "initial"
    db.upsert(NOTES, [CURRENT[0], CURRENT[2]], timeout=30)
    db.delete(NOTES, ids=[3], timeout=30)
    db.flush(NOTES, timeout=60)
    create(db, AUTO)
    db.insert(AUTO, AUTO_DATA, timeout=30)
    db.flush(AUTO, timeout=60)
    verify(db, uri)


async def async_search(uri):
    db = AsyncMilvusClient(uri=uri, timeout=30)
    try:
        assert await db.has_collection(NOTES)
        result = await db.search(
            NOTES,
            data=[SEED[1]["vector"]],
            anns_field="vector",
            limit=1,
            output_fields=["title"],
            timeout=20,
        )
        assert result[0][0]["id"] == 2 and result[0][0]["entity"]["title"] == "plane"
        print("PyMilvus AsyncMilvusClient passed")
    finally:
        await db.close()


def indexes(db, setup):
    vecs = np.random.default_rng(42).normal(size=(2048, 16)).astype("float32").tolist()
    data = [dict(id=i, vector=v, tenant=i % 2) for i, v in enumerate(vecs)]
    for kind, params, query in [
        ("HNSW", {"M": 16, "efConstruction": 120}, {"ef": 96}),
        ("IVF_FLAT", {"nlist": 16}, {"nprobe": 16}),
    ]:
        name = "local_test_" + kind.lower()
        if setup:
            assert not db.has_collection(name)
            s = db.create_schema(auto_id=False, enable_dynamic_field=True)
            s.add_field("id", DataType.INT64, is_primary=True)
            s.add_field("vector", DataType.FLOAT_VECTOR, dim=16)
            db.create_collection(name, schema=s, consistency_level="Strong")
            db.create_partition(name, "one")
            db.insert(name, data, partition_name="one", timeout=60)
            db.flush(name, timeout=90)
            idx = db.prepare_index_params()
            idx.add_index(
                field_name="vector",
                index_type=kind,
                metric_type="COSINE",
                params=params,
            )
            db.create_index(name, idx, timeout=120)
        db.load_partitions(name, ["one"], timeout=60)
        info = db.describe_index(name, "vector")
        assert info["index_type"] == kind, info
        assert info["indexed_rows"] == len(data) and info["state"] == "Finished", info
        assert "one" in db.list_partitions(name)
        alias = name + "_alias"
        if setup:
            db.create_alias(name, alias)
        assert alias in db.list_aliases(name)["aliases"]
        hits = db.search(
            alias,
            data=[vecs[1737]],
            partition_names=["one"],
            anns_field="vector",
            filter="tenant == 1",
            limit=3,
            output_fields=["tenant"],
            search_params=dict(metric_type="COSINE", params=query),
            timeout=30,
        )[0]
        assert (
            len(hits) == 3
            and hits[0]["id"] == 1737
            and all(h["entity"]["tenant"] == 1 for h in hits)
        ), hits
        print(
            f"{kind}: 2048 vectors, partition, alias, dynamic filters passed, index details {info}"
        )


def text_search(db, setup):
    name = "local_test_hybrid"
    if setup:
        assert not db.has_collection(name)
        s = db.create_schema(auto_id=False)
        s.add_field("id", DataType.INT64, is_primary=True)
        s.add_field("text", DataType.VARCHAR, max_length=256, enable_analyzer=True)
        s.add_field("dense", DataType.FLOAT_VECTOR, dim=4)
        s.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)
        s.add_function(Function("full_text", FunctionType.BM25, ["text"], ["sparse"]))
        idx = db.prepare_index_params()
        idx.add_index(field_name="dense", index_type="FLAT", metric_type="COSINE")
        idx.add_index(
            field_name="sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25"
        )
        db.create_collection(
            name, schema=s, index_params=idx, consistency_level="Strong", timeout=60
        )
        db.insert(
            name,
            [
                dict(id=r["id"], text=r["title"] + " transportation", dense=r["vector"])
                for r in SEED
            ],
        )
        db.flush(name, timeout=60)
    db.load_collection(name, timeout=60)
    match = db.search(name, data=["plane"], anns_field="sparse", limit=1)[0]
    assert match[0]["id"] == 2, match
    requests = [
        AnnSearchRequest(
            data=["plane"], anns_field="sparse", param={"metric_type": "BM25"}, limit=2
        ),
        AnnSearchRequest(
            data=[SEED[1]["vector"]],
            anns_field="dense",
            param={"metric_type": "COSINE"},
            limit=2,
        ),
    ]
    hits = db.hybrid_search(name, requests, ranker=RRFRanker(), limit=1, timeout=30)[0]
    assert hits[0]["id"] == 2, hits
    print("BM25 + dense RRF hybrid search passed")
    config = {
        "tokenizer": {
            "type": "language_identifier",
            "identifier": "lingua",
            "analyzers": {
                "default": {"tokenizer": "standard"},
                "English": {"type": "english"},
                "Chinese": {"tokenizer": "jieba"},
            },
        }
    }
    en = db.run_analyzer(
        "We are testing the languages used in these documents.",
        analyzer_params=config,
        timeout=45,
    )
    zh = db.run_analyzer(
        "这是一条中文向量检索测试记录", analyzer_params=config, timeout=45
    )
    assert "test" in en.tokens and zh.tokens
    print(f"Lingua en/zh passed, tokens {en.tokens} / {zh.tokens}")


def wait_restore(db, job):
    for _ in range(120):
        state = db.get_restore_snapshot_state(job, timeout=10)
        if state.state.endswith("Completed"):
            return
        if state.state.endswith("Failed"):
            raise RuntimeError(state)
        time.sleep(1)
    raise TimeoutError(state)


def restore(db):
    copy = "local_test_from_snapshot"
    assert not db.has_collection(copy)
    db.create_snapshot(SNAPSHOT, NOTES, timeout=60)
    job = db.restore_snapshot(SNAPSHOT, NOTES, copy, timeout=60)
    wait_restore(db, job)
    verify_notes(db, copy)
    assert rows(db, copy) == rows(db, NOTES)
    print("native snapshot restored")


def main():
    if not __debug__:
        raise RuntimeError("tests require assertions")
    uri = os.environ["MILVUS_URI"]
    op = sys.argv[1]
    if op == "clients":
        asyncio.run(async_search(uri))
        return
    db = MilvusClient(uri=uri, timeout=30)
    try:
        print("PyMilvus 3.0.7, server", db.get_server_version())
        if op == "write":
            write(db, uri)
        elif op == "verify":
            verify(db, uri)
        elif op in ("advanced", "reopen"):
            indexes(db, setup=op == "advanced")
            text_search(db, setup=op == "advanced")
            if op == "reopen":
                for name in ("local_test_from_snapshot", "test_parquet"):
                    verify_notes(db, name)
        elif op == "restore":
            restore(db)
        else:
            raise ValueError(op)
    finally:
        db.close()
    print(f"{op} PASS")


if __name__ == "__main__":
    main()
