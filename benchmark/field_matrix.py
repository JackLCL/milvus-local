"""Parity probe on disposable Local and three native Compose containers."""

import argparse
import hashlib
import json
import os
import tempfile
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
import numpy as np
import standalone
from ml_dtypes import bfloat16
from pymilvus import DataType, MilvusClient

N = 2055
FIELDS = [
    ("binary", DataType.BINARY_VECTOR, "BIN_FLAT", "HAMMING", 128),
    ("half", DataType.FLOAT16_VECTOR, "FLAT", "L2", 24),
    ("bfloat", DataType.BFLOAT16_VECTOR, "FLAT", "L2", 24),
    ("int8", DataType.INT8_VECTOR, "HNSW", "L2", 24),
    ("sparse", DataType.SPARSE_FLOAT_VECTOR, "SPARSE_INVERTED_INDEX", "IP", None),
]


def key(n):
    return f"k{n:05d}"


def vectors(kind, dim):
    rng = np.random.default_rng(2295)
    if kind == "binary":
        return [rng.bytes(dim // 8) for _ in range(N)]
    if kind == "sparse":
        return [{i + 10: 1.0, 5: 0.25} for i in range(N)]
    if kind == "int8":
        return list(rng.integers(-125, 125, (N, dim), dtype=np.int8))
    return list(
        rng.normal(size=(N, dim)).astype(np.float16 if kind == "half" else bfloat16)
    )


def check(db, mode, row):
    kind, dtype, index, metric, dim = row
    name = "matrix_" + kind
    samples = vectors(kind, dim)
    if mode == "write":
        assert not db.has_collection(name)
        s = db.create_schema(auto_id=False, enable_dynamic_field=True)
        s.add_field("pk", DataType.VARCHAR, max_length=32, is_primary=True)
        s.add_field("meta", DataType.JSON)
        s.add_field("tags", DataType.ARRAY, element_type=DataType.INT64, max_capacity=8)
        s.add_field("note", DataType.VARCHAR, max_length=128, nullable=True)
        s.add_field("feature", dtype, **({"dim": dim} if dim else {}))
        idx = db.prepare_index_params()
        knobs = {"M": 12, "efConstruction": 96} if index == "HNSW" else {}
        idx.add_index(
            field_name="feature", index_type=index, metric_type=metric, params=knobs
        )
        db.create_collection(
            name, schema=s, index_params=idx, consistency_level="Strong", timeout=90
        )
        rows = [
            dict(
                pk=key(i),
                feature=v,
                meta={"tenant": i % 7, "seq": i},
                tags=[i, i + 1],
                note=None if i % 2 else "航班",
                extra=i + 1,
            )
            for i, v in enumerate(samples)
        ]
        for start in range(0, N, 512):
            part = rows[start : start + 512]
            r = db.insert(name, data=part, timeout=60)
            assert r["insert_count"] == len(part)
        updated = dict(rows[42], extra=321, note="已更新", tags=[42, 314])
        assert db.upsert(name, data=[updated], timeout=60)["upsert_count"] == 1
        assert db.delete(name, ids=[key(11)], timeout=60)["delete_count"] == 1
        db.flush(name, timeout=90)
    db.load_collection(name, timeout=90)
    desc = db.describe_index(name, "feature")
    assert desc["index_type"] == index and desc["metric_type"] == metric, desc
    assert not db.get(name, ids=[key(11)], timeout=30)
    cond = 'meta["tenant"] == 0 and array_contains(tags, 314) and extra == 321'
    out = db.query(
        name,
        filter=cond,
        output_fields=["pk", "tags", "extra", "note", "meta"],
        timeout=30,
    )
    assert (
        len(out) == 1
        and out[0]["pk"] == key(42)
        and out[0]["note"] == "已更新"
        and out[0]["meta"]["seq"] == 42
    ), out
    hit = []
    for target in (0, 42, 1005, 2054):
        qopts = {"ef": 128} if index == "HNSW" else {}
        res = db.search(
            name,
            anns_field="feature",
            data=[samples[target]],
            limit=3,
            output_fields=["pk", "note", "extra"],
            search_params={"metric_type": metric, "params": qopts},
            consistency_level="Strong",
            timeout=45,
        )[0]
        assert res and res[0]["pk"] == key(target), res[:1]
        r = res[0]
        assert r["entity"].get("note") == (
            "已更新" if target == 42 else ("航班" if target % 2 == 0 else None)
        )
        assert r["entity"]["extra"] == (321 if target == 42 else target + 1)
        hit.append([r["pk"], round(float(r["distance"]), 3)])
    it = db.query_iterator(
        name,
        batch_size=173,
        filter="",
        output_fields=["pk", "extra", "tags", "note", "meta"],
        timeout=90,
    )
    raw = []
    try:
        while True:
            batch = it.next()
            if not batch:
                break
            raw.extend([dict(item) for item in batch])
    finally:
        it.close()
    assert len(raw) == N - 1
    raw.sort(key=lambda r: r["pk"])
    assert [r["pk"] for r in raw] == [key(i) for i in range(N) if i != 11]
    for row in raw:
        i = int(row["pk"][1:])
        assert row["meta"] == {"seq": i, "tenant": i % 7}
        assert row["extra"] == (321 if i == 42 else i + 1)
        assert list(row["tags"]) == ([42, 314] if i == 42 else [i, i + 1])
        assert row["note"] == (
            "已更新" if i == 42 else ("航班" if i % 2 == 0 else None)
        )
    digest = hashlib.sha256(
        json.dumps(
            raw, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    return dict(
        type=kind,
        rows=len(raw),
        index=index,
        metric=metric,
        metadata_sha256=digest,
        top1=hit,
    )


def run(uri, variant, mode, types):
    c = MilvusClient(uri=uri, timeout=90)
    try:
        actual = {}
        for row in FIELDS:
            if row[0] not in types:
                continue
            result = check(c, mode, row)
            actual[row[0]] = result
            print(json.dumps(dict(variant=variant, mode=mode, **result)), flush=True)
        return actual
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("package", type=Path)
    ap.add_argument(
        "--types",
        nargs="+",
        choices=[r[0] for r in FIELDS],
        default=[r[0] for r in FIELDS],
    )
    ap.add_argument("--cpus", default="4-7")
    args = ap.parse_args()
    if not __debug__ or not args.package.is_file():
        ap.error("provide a Local .run package and enable Python assertions")
    os.umask(0o077)
    standalone.CACHE.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=standalone.CACHE) as tmp:
        root = Path(tmp)
        with standalone.standalone(root, args.cpus, auto=True) as (uri, pids):
            assert len(pids) == 3
            ref = run(uri, "compose", "write", args.types)
        work = root / "home"
        work.mkdir()
        for stage in ["write", "restart"]:
            with standalone.local(work, args.cpus, args.package.resolve()) as (
                uri,
                pids,
            ):
                assert len(pids) == 1
                seen = run(uri, "local", stage, args.types)
                assert seen == ref, (stage, seen, ref)
    print(json.dumps(dict(confirmed=len(ref), status="pass")), flush=True)


if __name__ == "__main__":
    main()
