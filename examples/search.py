"""Insert two vectors, search and remove the temporary collection."""

import argparse
from contextlib import closing
from uuid import uuid4

from pymilvus import MilvusClient


def main(uri):
    name = "demo_" + uuid4().hex
    with closing(MilvusClient(uri=uri)) as db:
        db.create_collection(collection_name=name, dimension=2, metric_type="COSINE")
        try:
            rows = [{"id": 1, "vector": [1.0, 0.0]}, {"id": 2, "vector": [0.0, 1.0]}]
            result = db.insert(collection_name=name, data=rows)
            print("Inserted:", result["insert_count"])
            hits = db.search(
                collection_name=name,
                data=[[1.0, 0.0]],
                limit=1,
                consistency_level="Strong",
            )
            print("Closest ID:", hits[0][0]["id"])
        finally:
            db.drop_collection(collection_name=name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uri", default="http://127.0.0.1:19530")
    main(parser.parse_args().uri)
