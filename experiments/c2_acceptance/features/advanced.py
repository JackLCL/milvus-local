"""Independent reference values for text, schema, geometry, temporal, nested and MinHash behavior."""

import datetime as dt

import lingua
import numpy as np
from pymilvus import DataType as T
from pymilvus import Function, FunctionType, MilvusException
from pymilvus.client.embedding_list import EmbeddingList


def advanced(c, case):
    def schema():
        s = c.create_schema(auto_id=False, enable_dynamic_field=False)
        s.add_field("id", T.INT64, is_primary=True)
        s.add_field("v", T.FLOAT_VECTOR, dim=4)
        return s

    def indexes():
        p = c.prepare_index_params()
        p.add_index("v", index_type="FLAT", metric_type="COSINE")
        return p

    def create(name, schema, idx):
        c.create_collection(
            name,
            schema=schema,
            index_params=idx,
            consistency_level="Strong",
            timeout=75,
        )

    def pinyin(mode):
        options = {
            "type": "pinyin",
            "keep_original": True,
            "keep_full_pinyin": mode == 0,
            "keep_joined_full_pinyin": mode == 1,
            "keep_separate_first_letter": mode == 2,
        }
        result = c.run_analyzer(
            "中文测试",
            analyzer_params={"tokenizer": "jieba", "filter": [options]},
            timeout=45,
        ).tokens
        expected = [
            ["中文", "zhong", "wen", "测试", "ce", "shi"],
            ["中文", "zhongwen", "测试", "ceshi"],
            ["中文", "zw", "测试", "cs"],
        ]
        assert result == expected[mode], result
        return result

    for i, label in enumerate(("syllables", "joined", "initials")):
        case("analyzer.pinyin." + label, lambda: pinyin(i))

    def analyzer(kind, text):
        tokens = c.run_analyzer(text, analyzer_params={"type": kind}, timeout=60).tokens
        assert tokens
        return tokens

    for kind, text in [
        ("chinese", "机器学习和向量数据库"),
        ("standard", "Fuzzy numbers 56.88; product IDs."),
        ("english", "A fox searches for the quickest rabbits in the forest."),
    ]:
        case("analyzer." + kind, lambda: analyzer(kind, text))

    def cold_collection():
        lingua.create(c)
        assert c.has_collection(lingua.NAME)
        c.drop_collection(lingua.NAME)
        return "created"

    case("defaults.lingua_create_collection", cold_collection)

    def wrong_type():
        s = schema()
        s.add_field("tag", T.INT16, default_value=7)
        try:
            c.create_collection("reject_wrong_default", schema=s, timeout=25)
        except MilvusException as exc:
            assert (
                exc.code == 1100
                and "default_value" in str(exc)
                and not c.has_collection("reject_wrong_default")
            )
            return exc.code
        raise AssertionError(
            "Expected v3.0.8 to reject implicit Int64 as Int16 default"
        )

    case("error.int16_default", wrong_type)

    def geospatial():
        s = schema()
        s.add_field("geo", T.GEOMETRY)
        idx = indexes()
        idx.add_index("geo", index_type="RTREE")
        n = "spacetime_geo"
        create(n, s, idx)
        rows = [
            dict(id=i, v=[1.0, 2.0, 3.0, float(i)], geo=f"POINT ({i} {i})")
            for i in range(6)
        ]
        assert c.insert(n, rows)["insert_count"] == 6
        c.flush(n)
        c.load_collection(n)
        got = sorted(
            r["id"]
            for r in c.query(
                n,
                filter="ST_WITHIN(geo, 'POLYGON ((0 0,4 0,4 4,0 4,0 0))')",
                output_fields=["id"],
            )
        )
        assert got == [1, 2, 3], got
        return got

    case("geometry.rtree_within", geospatial)

    def temporal():
        s = schema()
        s.add_field("ts", T.TIMESTAMPTZ, nullable=True)
        idx = indexes()
        idx.add_index("ts", index_type="AUTOINDEX")
        n = "spacetime_time"
        create(n, s, idx)
        times = ["2025-03-01T00:00:00+08:00", "2025-02-28T16:00:00Z", None]
        rows = [
            dict(id=i, v=[1.0, 2.0, 3.0, float(i)], ts=stamp)
            for i, stamp in enumerate(times)
        ]
        assert c.insert(n, rows)["insert_count"] == 3
        c.flush(n)
        c.load_collection(n)
        vals = sorted(
            c.query(n, filter="id>=0", output_fields=["id", "ts"]),
            key=lambda d: d["id"],
        )
        assert vals[2]["ts"] is None and dt.datetime.fromisoformat(
            vals[0]["ts"]
        ) == dt.datetime.fromisoformat(vals[1]["ts"]) == dt.datetime.fromisoformat(
            times[0]
        ), vals
        return [r["ts"] for r in vals]

    case("time.timezone_and_null", temporal)

    def minhash():
        s = c.create_schema(auto_id=False)
        s.add_field("id", T.INT64, is_primary=True)
        s.add_field("text", T.VARCHAR, max_length=512)
        s.add_field("hashes", T.BINARY_VECTOR, dim=512)
        s.add_function(
            Function(
                "to_hash",
                FunctionType.MINHASH,
                ["text"],
                ["hashes"],
                params={"num_hashes": 16, "shingle_size": 3},
            )
        )
        idx = c.prepare_index_params()
        idx.add_index(
            "hashes",
            index_type="MINHASH_LSH",
            metric_type="MHJACCARD",
            params={"mh_lsh_band": 8},
        )
        n = "hashsearch"
        create(n, s, idx)
        q = "This example demonstrates two copies of the exact same sentence in our database."
        assert (
            c.insert(
                n,
                [
                    dict(
                        id=i,
                        text=q
                        if i < 2
                        else "Different unrelated text about apples and cherries and other fruits",
                    )
                    for i in range(3)
                ],
            )["insert_count"]
            == 3
        )
        c.flush(n)
        c.load_collection(n)
        hits = c.search(
            n,
            [q],
            anns_field="hashes",
            search_params={"metric_type": "MHJACCARD", "params": {}},
            limit=2,
        )[0]
        answer = sorted((r["id"], r["distance"]) for r in hits)
        assert answer == [(0, 1.0), (1, 1.0)], answer
        return answer

    case("minhash.lsh_duplicates", minhash)

    def multi(max_sim):
        s = schema()
        st = c.create_struct_field_schema()
        st.add_field("embedding", T.FLOAT_VECTOR, dim=8)
        st.add_field("seq", T.INT64)
        s.add_field(
            "parts", T.ARRAY, element_type=T.STRUCT, struct_schema=st, max_capacity=8
        )
        idx = indexes()
        metric = "MAX_SIM_COSINE" if max_sim else "COSINE"
        idx.add_index(
            "parts[embedding]",
            index_type="HNSW",
            metric_type=metric,
            params={"M": 16, "efConstruction": 100},
        )
        n = "multifield_max" if max_sim else "multifield_elem"
        create(n, s, idx)
        data = (
            np.random.default_rng(888)
            .standard_normal((64, 3, 8), dtype=np.float32)
            .tolist()
        )
        rows = [
            dict(
                id=i,
                v=[1.0, 0.0, 0.0, 0.0],
                parts=[dict(seq=i * 3 + j, embedding=e) for j, e in enumerate(events)],
            )
            for i, events in enumerate(data)
        ]
        assert c.insert(n, rows)["insert_count"] == 64
        c.flush(n)
        c.load_collection(n)
        if max_sim:
            q = EmbeddingList()
            for v in data[10]:
                q.add(v)
            expr = ""
        else:
            q = data[10][1]
            expr = "element_filter(parts, $[seq] == 31)"
        hits = c.search(
            n,
            data=[q],
            anns_field="parts[embedding]",
            filter=expr,
            search_params={"metric_type": metric, "params": {"ef": 64}},
            limit=3,
        )[0]
        assert hits[0]["id"] == 10
        if not max_sim:
            assert len(hits) == 1
        return hits[0]["id"]

    case("struct.element_filter", lambda: multi(False))
    case("struct.embedding_max_sim", lambda: multi(True))

    def evolve():
        n = "typed_evolve"
        create(n, schema(), indexes())
        assert c.insert(n, [dict(id=1, v=[0.0, 0.0, 0.0, 1.0])])["insert_count"] == 1
        c.flush(n)
        c.add_collection_field(n, "comment", T.VARCHAR, max_length=16, nullable=True)
        assert c.get(n, [1], output_fields=["comment"])[0]["comment"] is None
        c.alter_collection_field(n, "comment", dict(max_length=64))
        text = "Extension with more than sixteen bytes"
        assert (
            c.upsert(n, [dict(id=1, comment=text)], partial_update=True)["upsert_count"]
            == 1
        )
        assert c.get(n, [1], output_fields=["comment"])[0]["comment"] == text
        c.drop_collection_field(n, "comment")
        names = [f["name"] for f in c.describe_collection(n)["fields"]]
        assert names == ["id", "v"]
        return names

    case("schema.add_alter_drop", evolve)
