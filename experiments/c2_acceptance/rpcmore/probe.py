"""Compare nontrivial and legacy RPCs on clean single-node instances."""

import json
import os
import sys
import threading
import time
import traceback
from contextlib import closing, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import grpc
from admin.check import private_compose, private_local, targets
from compare import differences
from google.protobuf.message_factory import GetMessageClass
from pair import save
from pymilvus import DataType, Function, FunctionType, MilvusClient
from pymilvus.grpc_gen import common_pb2
from pymilvus.grpc_gen import milvus_pb2 as m
from pymilvus.grpc_gen.milvus_pb2_grpc import MilvusServiceStub
from replica.probe import run as replicate
from rpcmore.sources import FIXED, PIN, RLS, SCOPES, evidence
from rpcmore.tei import Handler


@contextmanager
def fixture(mode, out):
    if mode == "local":
        with (
            private_local(out) as (uri, _),
            ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
        ):
            th = threading.Thread(target=server.serve_forever, daemon=True)
            th.start()
            try:
                yield uri, "http://127.0.0.1:" + str(server.server_port)
            finally:
                server.shutdown()
                th.join(3)
    else:
        base = targets.services

        def services(key, secret):
            name, spec = base(key, secret)
            spec["testtei"] = dict(
                image="python:3.8.20-slim-bookworm",
                entrypoint=[
                    "python",
                    "-B",
                    "-c",
                    Path(__file__).with_name("tei.py").read_text(),
                ],
                user="65534:65534",
                read_only=True,
                stop_grace_period="1s",
                network_mode="service:" + name,
            )
            return name, spec

        with patch.object(targets, "services", services), private_compose() as (uri, _):
            yield uri, "http://127.0.0.1:8989"


def embedding(c, r, endpoint, record):
    table = "TeiProbe"

    def function(size):
        return Function(
            name="tei",
            function_type=FunctionType.TEXTEMBEDDING,
            input_field_names=["text"],
            output_field_names=["vec"],
            params={
                "provider": "TEI",
                "endpoint": endpoint,
                "max_client_batch_size": str(size),
            },
        )

    s = c.create_schema(auto_id=False)
    s.add_field("id", DataType.INT64, is_primary=True)
    s.add_field("text", DataType.VARCHAR, max_length=80)
    s.add_field("vec", DataType.FLOAT_VECTOR, dim=4)
    s.add_function(function(8))
    idx = c.prepare_index_params()
    idx.add_index(field_name="vec", index_type="FLAT", metric_type="COSINE")
    c.create_collection(
        table, schema=s, index_params=idx, consistency_level="Strong", timeout=20
    )

    def schema():
        return r.DescribeCollection(
            m.DescribeCollectionRequest(collection_name=table), timeout=10
        ).schema.functions[0]

    def size():
        return int(
            next(p.value for p in schema().params if p.key == "max_client_batch_size")
        )

    before = size()
    c.insert(table, [{"id": 1, "text": "a"}])
    fn = schema()
    for param in fn.params:
        if param.key == "max_client_batch_size":
            param.value = "4"
    response = r.AlterCollectionFunction(
        m.AlterCollectionFunctionRequest(
            collection_name=table, function_name="tei", functionSchema=fn
        ),
        timeout=20,
    )
    print("alter", response)
    after = size()
    c.insert(table, [{"id": 2, "text": "abcd"}])
    vals = sorted(
        [int(row["id"]), list(map(float, row["vec"]))]
        for row in c.query(
            table,
            filter="id>0",
            output_fields=["id", "vec"],
            consistency_level="Strong",
        )
    )
    record(
        "AlterCollectionFunction",
        code=response.code,
        classification="positive",
        before=before,
        after=after,
        rows=vals,
        met=response.code == 0
        and before == 8
        and after == 4
        and vals == [[1, [1.0, 2.0, 3.0, 1.0]], [2, [1.0, 2.0, 3.0, 4.0]]],
    )
    c.drop_collection(table)


def eventually(task, seconds=18):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if task():
            return True
        time.sleep(0.25)
    return False


def replay(uri, c, record):
    def capture(k, **row):
        assert row["met"], row
        if k == "ReplicateMessage":
            record(k, classification="fixed_rejection", **row)
        elif k == "CreateReplicateStream":
            record(k, classification="requires_secondary", code=None, **row)

    replicate(uri, c, capture)
    c.drop_collection("WalProbe")


def fixed(r, table, seg, record):
    policy = dict(
        policy_name="positive", actions=[0], using_expr="id > 0", policy_type=1
    )
    vector = m.VectorsArray(data_array={"dim": 2, "float_vector": {"data": [1.0, 2.0]}})
    fields = {
        "CreateRowPolicy": policy,
        "UpdateRowPolicy": dict(policy, policy_type=2, using_expr="id > 2"),
        "DropRowPolicy": dict(policy_name="positive"),
        "SetRLSPrincipalTags": dict(principal_name="root", tags='{"dept":"admin"}'),
        "GetRLSPrincipalTags": dict(principal_name="root"),
        "DeleteRLSPrincipalTags": dict(principal_name="root", tag_keys=["dept"]),
        "CalcDistance": dict(
            op_left=vector,
            op_right=vector,
            params=[common_pb2.KeyValuePair(key="metric", value="L2")],
        ),
        "ListIndexedSegment": dict(index_name="vector"),
        "DescribeSegmentIndexData": dict(index_name="vector", segmentsIDs=[seg]),
        "DropCollectionFunction": dict(function_name="legacy"),
        "AddCollectionFunction": dict(
            functionSchema={
                "name": "legacy",
                "type": 1,
                "input_field_names": ["text"],
                "output_field_names": ["dense"],
            }
        ),
    }
    for key, (code, reason) in FIXED.items():
        if key == "ReplicateMessage":
            continue
        payload = fields.get(key, {}).copy()
        if key != "CalcDistance":
            payload["collection_name"] = table
        if key in RLS:
            payload["db_name"] = "default"
        req_type = (
            m.DESCRIPTOR.services_by_name["MilvusService"]
            .methods_by_name[key]
            .input_type
        )
        request = GetMessageClass(req_type)(**payload)
        response = getattr(r, key)(request, timeout=12)
        status = getattr(response, "status", response)
        why = reason in status.reason
        record(
            key,
            classification="fixed_rejection",
            code=status.code,
            reason_matches=why,
            met=status.code == code and why,
        )
        if not why:
            print("Unexpected reason", key, status.reason[:150])


def capacity(c, r, record):
    name = "CapacityProbe"
    src, dst = "__default_resource_group", "otherpool"
    c.create_collection(name, dimension=4, num_shards=1, consistency_level="Strong")
    c.create_resource_group(dst)

    def reps():
        info = r.GetReplicas(
            m.GetReplicasRequest(collection_name=name, with_shard_nodes=True),
            timeout=10,
        )
        assert not info.status.code, info.status
        return info.replicas

    def rows():
        return sorted(
            int(row["id"])
            for row in c.query(
                name,
                filter="id>0",
                output_fields=["id"],
                consistency_level="Strong",
                timeout=12,
            )
        )

    def segs():
        result = r.GetQuerySegmentInfo(
            m.GetQuerySegmentInfoRequest(collectionName=name), timeout=10
        )
        assert not result.status.code
        return [s for s in result.infos if s.num_rows and s.state == 3]

    def balance(node, ids):
        return r.LoadBalance(
            m.LoadBalanceRequest(
                src_nodeID=node, collectionName=name, sealed_segmentIDs=ids
            ),
            timeout=20,
        )

    (info,) = reps()
    (node,) = info.node_ids
    print("initial", info)
    empty = balance(node, [])
    print("balance empty", empty)
    c.insert(name, [{"id": 1, "vector": [1.0, 2.0, 3.0, 4.0]}])
    c.flush(name)
    c.release_collection(name)
    c.load_collection(name, timeout=25)
    current = r.GetQuerySegmentInfo(
        m.GetQuerySegmentInfoRequest(collectionName=name), timeout=10
    )
    print("segment", current)
    assert eventually(lambda: len(segs()) == 1), current
    seg = segs()[0].segmentID
    fixed(r, name, seg, record)
    loaded = balance(node, [seg])
    print("balance loaded", loaded.code)
    record(
        "LoadBalance",
        classification="no_destination",
        code=loaded.code,
        empty_code=empty.code,
        rows=rows(),
        met=empty.code == 0
        and loaded.code == 2
        and "no available destination" in loaded.reason
        and rows() == [1],
    )

    def available(rg):
        return c.describe_resource_group(rg).num_available_node

    assert (
        available(src) == 1 and available(dst) == 0 and info.resource_group_name == src
    )
    transfer = r.TransferNode(
        m.TransferNodeRequest(
            source_resource_group=src, target_resource_group=dst, num_node=1
        ),
        timeout=15,
    )
    print("node transfer", transfer)
    moved = eventually(lambda: available(dst) == 1 and available(src) == 0)
    print(
        "moved?", moved, "replica", reps(), "capacity", available(src), available(dst)
    )
    record(
        "TransferNode",
        classification="positive",
        code=transfer.code,
        moved=moved,
        met=transfer.code == 0 and moved,
    )
    replica = r.TransferReplica(
        m.TransferReplicaRequest(
            source_resource_group=src,
            target_resource_group=dst,
            num_replica=1,
            collection_name=name,
        ),
        timeout=20,
    )
    print("replica transfer", replica)
    correct = (
        eventually(
            lambda: any(
                rep.resource_group_name == dst and node in rep.node_ids
                for rep in reps()
            )
        )
        if not replica.code
        else False
    )
    print("replica", reps())
    got = rows() if correct else []
    record(
        "TransferReplica",
        classification="positive",
        code=replica.code,
        assigned=correct,
        rows=got,
        met=replica.code == 0 and correct and got == [1],
    )
    c.drop_collection(name)


def execute(mode, out):
    data = {}
    errors = []

    def record(k, **row):
        assert k not in data
        row["positive"] = row["met"] and row["classification"] == "positive"
        data[k] = row
        print(k, row)
        with (out / (mode + ".jsonl")).open("a") as f:
            print(json.dumps(dict(case=k, **row)), file=f)

    with fixture(mode, out) as (uri, endpoint):
        assert uri.startswith("http://127.0.0.1:")
        with (
            closing(MilvusClient(uri, timeout=25)) as c,
            grpc.insecure_channel(uri[7:]) as ch,
        ):
            assert c.get_server_version() == "3.0.8" and not c.list_collections()
            rpc = MilvusServiceStub(ch)
            for task in [
                lambda: replay(uri, c, record),
                lambda: embedding(c, rpc, endpoint, record),
                lambda: capacity(c, rpc, record),
            ]:
                try:
                    task()
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    traceback.print_exc()
    save(out / (mode + ".json"), data)
    if errors and set(data) == set(SCOPES):
        raise RuntimeError(f"Fixture error after RPC checks: {errors}")


if __name__ == "__main__":
    if sys.argv[1] == "run":
        execute(sys.argv[2], Path(sys.argv[3]))
    else:
        out = Path(sys.argv[2])
        left, right = [
            json.loads((out / (side + ".json")).read_text())
            for side in ("local", "compose")
        ]
        diff = differences(left, right, set(SCOPES))
        sources = evidence()
        cases = {
            k: dict(
                scope=v, local=left.get(k), compose=right.get(k), sources=sources[k]
            )
            for k, v in SCOPES.items()
        }
        positive = sorted(k for k in SCOPES if k not in diff and left[k]["positive"])
        fixed_rejections = sorted(
            k
            for k in FIXED
            if k not in diff and left[k]["classification"] == "fixed_rejection"
        )
        review = dict(
            version="3.0.8",
            source=PIN,
            engine=os.environ["C2_SHA"],
            image=os.environ["C2_COMPOSE"],
            expected=len(cases),
            matched=len(set(cases) - set(diff)),
            cases=cases,
            diff=diff,
            positive=positive,
            fixed_rejections=fixed_rejections,
        )
        save(out / "summary.json", review)
        save(out / "diff.json", diff)
        print(
            "rpcmore",
            review["matched"],
            "/",
            len(cases),
            "positive",
            positive,
            "fixed",
            len(fixed_rejections),
            "differences",
            sorted(diff),
        )
        sys.exit(int(bool(diff)))
