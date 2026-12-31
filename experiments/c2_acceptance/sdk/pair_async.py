"""Async SDK parity probe. Use the two isolated fixtures in run.sh."""

import asyncio
import json
import sys

from pymilvus import AsyncMilvusClient, DataType, MilvusException


def record(key, value):
    print("PAIR " + json.dumps([key, value], ensure_ascii=False))


async def err(task):
    try:
        await task
    except MilvusException as exc:
        return exc.code
    return 0


def rows(items):
    return sorted(f"{x['id']}:{x['label']}" for x in items)


async def main():
    n = "pair_async"
    c = AsyncMilvusClient(sys.argv[1], timeout=30)

    async def query():
        return rows(
            await c.query(
                n,
                filter="id > 0",
                output_fields=["id", "label"],
                consistency_level="Strong",
            )
        )

    async def search(expr):
        result = await c.search(
            n,
            data=[[1.0, 0.0, 0.0, 0.0]],
            anns_field="vector",
            filter=expr,
            limit=3,
            consistency_level="Strong",
        )
        return [int(x["id"]) for x in result[0]]

    try:
        if len(sys.argv) > 2:
            result = await c.query(
                "pair_interop",
                filter="id > 0",
                output_fields=["id", "label"],
                consistency_level="Strong",
            )
            record("cross_query", rows(result))
            top = await c.search(
                "pair_interop",
                data=[[4.0, 3.0, 2.0, 1.0]],
                anns_field="vector",
                limit=4,
                consistency_level="Strong",
            )
            record("cross_search", [str(x["id"]) for x in top[0]])
            return
        record("missing", await err(c.describe_collection(n)))
        schema = c.create_schema(auto_id=False, enable_dynamic_field=False)
        schema.add_field("id", DataType.INT64, is_primary=True)
        schema.add_field("vector", DataType.FLOAT_VECTOR, dim=4)
        schema.add_field("label", DataType.VARCHAR, max_length=128)
        await c.create_collection(n, schema=schema, consistency_level="Strong")
        record("created", await c.has_collection(n))
        index = c.prepare_index_params()
        index.add_index(
            field_name="vector",
            metric_type="COSINE",
            index_type="FLAT",
            index_name="visible",
        )
        await c.create_index(n, index)
        record("indexes", await c.list_indexes(n))
        await c.load_collection(n)
        record("loaded", True)
        initial = [
            dict(id=11, label="beta", vector=[1.0, 0.0, 0.0, 0.0]),
            dict(id=22, label="alpha", vector=[0.8, 0.6, 0.0, 0.0]),
            dict(id=33, label="alpha", vector=[0.0, 1.0, 0.0, 0.0]),
        ]
        record("inserted", (await c.insert(n, initial))["insert_count"])
        record("search", await search(""))
        record("filtered", await search("label == 'alpha'"))
        record("query", await query())
        record(
            "get",
            rows(
                await c.get(
                    n,
                    ids=[22],
                    output_fields=["id", "label"],
                    consistency_level="Strong",
                )
            ),
        )
        record("bad_filter", await err(c.query(n, filter="id >", output_fields=["id"])))
        record(
            "upserted",
            (
                await c.upsert(
                    n, [dict(id=22, label="更新", vector=[0.0, 0.0, 1.0, 0.0])]
                )
            )["upsert_count"],
        )
        record("updated", await query())
        record("deleted", (await c.delete(n, ids=[33]))["delete_count"])
        record("remaining", await query())
        await c.flush(n)
        record("flushed", True)
        await c.release_collection(n)
        record("released", True)
        await c.load_collection(n)
        record("reloaded", await query())
        await c.close()
        c = AsyncMilvusClient(sys.argv[1], timeout=30)
        record("reconnected", await query())
        await c.drop_collection(n)
        record("absent", not await c.has_collection(n))
        other = dict(
            id=9007199254740999, label="Python中文", vector=[0.0, 0.0, 0.0, 1.0]
        )
        record(
            "cross_insert", (await c.insert("pair_interop", [other]))["insert_count"]
        )
    finally:
        await c.close()


if __name__ == "__main__":
    asyncio.run(main())
