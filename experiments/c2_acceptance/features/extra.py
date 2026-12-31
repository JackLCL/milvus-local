"""Typed index and query cases, with independent reference answers."""

import hashlib
import math

import numpy as np
from pymilvus import AnnSearchRequest, WeightedRanker
from pymilvus import DataType as T

N = 2112
DIM = 32


def sorted_ids(rows):
    return sorted(int(r["id"]) for r in rows)


def digest(ids):
    return hashlib.sha256(np.asarray(ids, dtype="<i8").tobytes()).hexdigest()


def index_ready(c, n, field, kind):
    d = c.describe_index(n, field)
    assert d["index_type"] == kind or kind == "AUTOINDEX", d
    assert (
        d["state"] == "Finished"
        and d["indexed_rows"] == N
        and d["total_rows"] == N
        and d["pending_index_rows"] == 0
    ), d
    return d["index_type"]


def extra(c, case):
    n = "typed"
    x = np.random.default_rng(9840).standard_normal((N, DIM), dtype=np.float32)
    x /= np.linalg.norm(x, axis=1)[:, None]

    def seed():
        s = c.create_schema(auto_id=False, enable_dynamic_field=True)
        s.add_field("id", T.INT64, is_primary=True)
        s.add_field("v", T.FLOAT_VECTOR, dim=DIM)
        s.add_field("i", T.INT64)
        s.add_field("b", T.BOOL)
        s.add_field("label", T.VARCHAR, max_length=48)
        s.add_field("bucket", T.INT32)
        s.add_field("memo", T.VARCHAR, max_length=48, nullable=True)
        s.add_field("tag", T.INT64, default_value=7)
        s.add_field("doc", T.JSON)
        s.add_field("tags", T.ARRAY, element_type=T.INT32, max_capacity=8)
        s.add_field(
            "text", T.VARCHAR, max_length=96, enable_analyzer=True, enable_match=True
        )
        c.create_collection(n, schema=s, consistency_level="Strong")
        for first in range(0, N, 528):
            rows = [
                dict(
                    id=i,
                    v=x[i],
                    i=i - 1000,
                    b=i % 3 == 0,
                    label=f"flight{i:05}",
                    bucket=i % 8,
                    memo=None if i % 4 == 0 else "ok",
                    doc={
                        "year": 2022 + i % 4,
                        "owner": {"id": i},
                        "codes": [3, i + 10],
                    },
                    tags=[i, i + 1],
                    text="slow red kite" if i % 3 else "red slow kite",
                    dynamic_score=i + 1,
                )
                for i in range(first, first + 528)
            ]
            assert c.insert(n, rows)["insert_count"] == len(rows)
        c.flush(n, timeout=90)
        idx = c.prepare_index_params()
        idx.add_index("v", index_name="dense", index_type="FLAT", metric_type="IP")
        c.create_index(n, idx, timeout=120)
        return index_ready(c, n, "dense", "FLAT")

    if not case("typed.ingest_flush_flat", seed):
        return

    def scalar(field, kind, params):
        idx = c.prepare_index_params()
        name = field + "_idx"
        idx.add_index(field, index_name=name, index_type=kind, params=params)
        c.create_index(n, idx, timeout=100)
        return index_ready(c, n, name, kind)

    for field, kind, params in [
        ("i", "STL_SORT", {}),
        ("b", "BITMAP", {}),
        ("label", "TRIE", {}),
        ("bucket", "INVERTED", {}),
        ("doc", "INVERTED", dict(json_cast_type="double", json_path='doc["year"]')),
        ("tags", "INVERTED", {}),
    ]:
        case("scalar." + field + "." + kind, lambda: scalar(field, kind, params))
    c.load_collection(n, timeout=90)

    def check_filter(expr, fn, **kw):
        rows = c.query(n, filter=expr, output_fields=["id"], **kw)
        result = sorted_ids(rows)
        expected = [i for i in range(N) if fn(i)]
        assert result == expected, (
            len(result),
            len(expected),
            result[:5],
            expected[:5],
        )
        return [len(result), digest(result)]

    for name, expr, fn in [
        ("range", "-20<=i<120 and b==true", lambda i: 980 <= i < 1120 and i % 3 == 0),
        ("prefix", 'label like "flight000%"', lambda i: i < 100),
        ("suffix", 'label like "%57"', lambda i: i % 100 == 57),
        ("nullable", "memo is null", lambda i: i % 4 == 0),
        ("default", "tag==7", lambda i: True),
        ("dynamic", "dynamic_score >= 2012", lambda i: i >= 2011),
        ("json_path", 'doc["year"] == 2025', lambda i: i % 4 == 3),
        ("json_numeric", 'doc["owner"]["id"] in [0,4,8]', lambda i: i in (0, 4, 8)),
        (
            "array_len",
            "array_length(tags)==2 and array_contains_all(tags,[88,89])",
            lambda i: i == 88,
        ),
        (
            "array_any",
            "array_contains_any(tags,[11,25])",
            lambda i: i in (10, 11, 24, 25),
        ),
        ("json_any", 'json_contains_any(doc["codes"],[11,25])', lambda i: i in (1, 15)),
        ("phrase", 'phrase_match(text,"slow red")', lambda i: i % 3 != 0),
        ("text_match", 'text_match(text,"kite") and bucket == 0', lambda i: i % 8 == 0),
        ("modulo", "id%17==4 and bucket!=0", lambda i: i % 17 == 4 and i % 8 != 0),
    ]:
        case("filter." + name, lambda: check_filter(expr, fn))
    case(
        "filter.template",
        lambda: check_filter(
            "bucket in {items} and i < {upper}",
            lambda i: i % 8 in (1, 3) and i < 1040,
            filter_params=dict(items=[1, 3], upper=40),
        ),
    )

    def ordered():
        rows = c.query(
            n,
            filter="i > 0",
            order_by_fields=[dict(field="i", order="desc")],
            limit=8,
            offset=2,
            output_fields=["id", "i"],
        )
        ids = [r["id"] for r in rows]
        assert ids == list(range(N - 3, N - 11, -1)), ids
        return ids

    case("query.order_limit_offset", ordered)

    def groups():
        rows = c.query(
            n,
            filter="",
            output_fields=["bucket", "count(*)"],
            group_by_fields=["bucket"],
            order_by_fields=[dict(field="bucket", order="desc")],
            limit=12,
        )
        result = [(int(r["bucket"]), int(r["count(*)"])) for r in rows]
        assert result == [(i, N // 8) for i in reversed(range(8))], result
        return result

    case("query.group_count_order", groups)
    q = 981
    scores = x @ x[q]
    rank = np.argsort(-scores)

    def near(first=0, k=10, **kwargs):
        hits = c.search(n, anns_field="v", limit=k, **kwargs)[0]
        ids = [int(a["id"]) for a in hits]
        assert ids == rank[first : first + k].tolist(), (
            ids,
            rank[first : first + k].tolist(),
        )
        assert np.allclose([float(a["distance"]) for a in hits], scores[ids], atol=2e-5)
        return ids

    case("search.by_pk", lambda: near(ids=[q]))
    case("search.page", lambda: near(4, 12, data=[x[q]], offset=4))
    case(
        "search.range",
        lambda: near(
            1,
            7,
            data=[x[q]],
            search_params={
                "metric_type": "IP",
                "params": {"radius": 0.0, "range_filter": 0.99},
            },
        ),
    )

    def iterator():
        it = c.search_iterator(
            n, data=[x[q]], anns_field="v", batch_size=7, limit=35, output_fields=["id"]
        )
        ids = []
        try:
            for _ in range(7):
                batch = it.next()
                if not batch:
                    break
                ids.extend(int(h.id if hasattr(h, "id") else h["id"]) for h in batch)
        finally:
            it.close()
        assert ids == rank[:35].tolist(), (ids, rank[:35].tolist())
        return ids

    case("search.iterator", iterator)

    def grouped():
        hits = c.search(
            n,
            data=[x[q]],
            anns_field="v",
            group_by_field="bucket",
            group_size=2,
            strict_group_size=True,
            output_fields=["bucket"],
            limit=8,
        )[0]
        result = {str(i): [] for i in range(8)}
        for a in hits:
            result[str(a["entity"]["bucket"])].append(a["id"])
        for i in range(8):
            assert result[str(i)] == [int(j) for j in rank if j % 8 == i][:2], result
        return result

    case("search.group_by", grouped)

    def rerank():
        reqs = [
            AnnSearchRequest(
                data=[x[k]], anns_field="v", param={"metric_type": "IP"}, limit=15
            )
            for k in [q, 110]
        ]
        hits = c.hybrid_search(n, reqs, ranker=WeightedRanker(0.95, 0.05), limit=10)[0]
        assert hits[0]["id"] == q
        return [a["id"] for a in hits]

    case("hybrid.weighted", rerank)

    def partial():
        assert (
            c.upsert(n, [dict(id=17, memo="new")], partial_update=True)["upsert_count"]
            == 1
        )
        r = c.get(n, ids=[17], output_fields=["memo", "bucket", "i", "v"])[0]
        assert (
            r["memo"] == "new"
            and r["bucket"] == 1
            and r["i"] == -983
            and np.array_equal(np.asarray(r["v"], dtype=np.float32), x[17])
        )

    case("upsert.partial", partial)

    def mmap():
        c.release_collection(n)
        c.alter_index_properties(n, "dense", properties={"mmap.enabled": True})
        c.load_collection(n, timeout=90)
        return near(data=[x[q]])

    case("index.mmap_reopen", mmap)
    c.drop_collection(n, timeout=60)

    def vector(kind, build, query, metric="COSINE"):
        name = "accept_" + kind.lower()
        binary = kind.startswith("BIN_")
        sparse = kind.startswith("SPARSE_")
        dim = 128 if binary else DIM
        s = c.create_schema(auto_id=False)
        s.add_field("id", T.INT64, is_primary=True)
        if sparse:
            s.add_field("v", T.SPARSE_FLOAT_VECTOR)
        else:
            s.add_field("v", T.BINARY_VECTOR if binary else T.FLOAT_VECTOR, dim=dim)
        c.create_collection(name, schema=s, consistency_level="Strong", timeout=35)
        try:
            rng = np.random.default_rng(301)
            data = (
                [rng.bytes(16) for _ in range(N)]
                if binary
                else (
                    [{i + 1: 1.0, 0: 0.001} for i in range(N)] if sparse else x.tolist()
                )
            )
            assert (
                c.insert(
                    name, [dict(id=i, v=v) for i, v in enumerate(data)], timeout=40
                )["insert_count"]
                == N
            )
            c.flush(name, timeout=90)
            idx = c.prepare_index_params()
            idx.add_index(
                "v", index_name="idx", index_type=kind, metric_type=metric, params=build
            )
            c.create_index(name, idx, timeout=120)
            resolved = index_ready(c, name, "idx", kind)
            c.load_collection(name, timeout=90)
            targets = [20, 42, 1833, 1981]
            hits = c.search(
                name,
                data=[data[i] for i in targets],
                anns_field="v",
                search_params={"metric_type": metric, "params": query},
                limit=10,
            )
            assert len(hits) == len(targets)
            ranks = []
            for pick, r in zip(targets, hits):
                ids = [h["id"] for h in r]
                assert (
                    len(set(ids)) == len(ids)
                    and pick in ids
                    and all(math.isfinite(h["distance"]) for h in r)
                )
                ranks.append(ids.index(pick) + 1)
            return dict(resolved=resolved, rows=N, metric=metric, self_ranks=ranks)
        finally:
            c.drop_collection(name, timeout=60)

    for kind, params, query, metric in [
        ("AUTOINDEX", {}, {}, "COSINE"),
        ("IVF_SQ8", {"nlist": 16}, {"nprobe": 12}, "COSINE"),
        ("IVF_PQ", {"nlist": 16, "m": 8, "nbits": 4}, {"nprobe": 12}, "L2"),
        (
            "IVF_RABITQ",
            {"nlist": 16, "refine": "true", "refine_type": "SQ8"},
            {"nprobe": 12, "rbq_bits_query": 8, "refine_k": 5.0},
            "L2",
        ),
        ("BIN_IVF_FLAT", {"nlist": 16}, {"nprobe": 16}, "JACCARD"),
        ("SPARSE_WAND", {}, {}, "IP"),
        ("SCANN", {"nlist": 16}, {"nprobe": 16, "reorder_k": 80}, "COSINE"),
        ("DISKANN", {}, {"search_list": 48}, "L2"),
    ]:
        case("index." + kind, lambda: vector(kind, params, query, metric))
