from pymilvus import MilvusClient
from uuid import uuid4

db = MilvusClient(uri="http://127.0.0.1:19530")
name = "notes_" + uuid4().hex
db.create_collection(collection_name=name, dimension=3, metric_type="COSINE")
try:
    rows = [
        {"id": 1, "user": "sam", "text": "报告用中文写", "vector": [0.9, 0.1, 0.0]},
        {"id": 2, "user": "sam", "text": "使用深色模式", "vector": [0.0, 0.1, 0.9]},
        {"id": 3, "user": "lee", "text": "报告用英文写", "vector": [1.0, 0.0, 0.0]},
    ]
    result = db.insert(collection_name=name, data=rows)
    print("Inserted:", result["insert_count"])
    hits = db.search(collection_name=name, data=[[1.0, 0.0, 0.0]],
                     filter='user == "sam"', limit=1,
                     output_fields=["text"], consistency_level="Strong")
    print("Top match:", hits[0][0]["entity"]["text"])
    assert hits[0][0]["id"] == 1
finally:
    db.drop_collection(collection_name=name)
    db.close()
