"""Admin differential acceptance against two isolated, empty deployments."""

import csv
import hashlib
import io
import json
import logging
import os
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
from collections import Counter
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import grpc
from google.protobuf.message_factory import GetMessageClass
from minio import Minio
from pymilvus import (
    DataType,
    Function,
    FunctionType,
    MilvusClient,
    MilvusException,
    __version__,
)
from pymilvus.client.prepare import Prepare
from pymilvus.grpc_gen import common_pb2, rg_pb2
from pymilvus.grpc_gen import milvus_pb2 as m
from pymilvus.grpc_gen import milvus_pb2_grpc as g

ROOT = Path(__file__).resolve().parents[3]
IDLE = ROOT / ".cache"
BINARY = ROOT / "out/milvus"
ENGINE = os.getenv("C2_SHA") or json.loads((ROOT / "out/manifest.json").read_text())["sha256"]
IMAGE = "sha256:ac984671b9c46e84b401971706fea9dd5b14876faffe5606fb7d1bc6a472cb98"
sys.path.insert(0, str(ROOT / "tests/sdk"))
import suite  # noqa: E402
import targets  # noqa: E402

if not __debug__:
    raise RuntimeError("Assertions are required")

UNSET = object()
MISSING = "AdminMissing"
TABLE = "AdminTable"
ALT = "AdminAlt"
DB = "admincheck"
PART = "adminpart"
USER = "admincheckuser"
ROLE = "admincheckrole"
GROUP = "adminprivileges"
RG = "adminresources"


class Trace(grpc.UnaryUnaryClientInterceptor):
    """Record dispatched names and wire status only. No request bodies, URLs or headers."""

    def __init__(self):
        self.events = []

    def intercept_unary_unary(self, continuation, details, request):
        rpc = details.method.split("/")[-1]
        call = continuation(details, request)
        record = {"name": rpc}
        self.events.append(record)

        def finish(future):
            try:
                response = future.result()
                status = getattr(
                    response, "status", getattr(response, "alter_status", response)
                )
                record["code"] = int(getattr(status, "code", 0)) or int(
                    getattr(status, "error_code", 0)
                )
            except grpc.RpcError as e:
                record["code"] = e.code().name
            except Exception as e:
                record["code"] = type(e).__name__

        call.add_done_callback(finish)
        return call


class Cases:
    def __init__(self, trace, path):
        self.trace = trace
        self.path = path
        self.items = {}

    def __call__(
        self,
        name,
        task,
        want=UNSET,
        *,
        transform=lambda x: x,
        reject=False,
        probe=False,
    ):
        assert name not in self.items
        item = {
            "case": name,
            "intent": "negative" if reject else "probe" if probe else "positive",
        }
        if want is not UNSET:
            item["expected"] = want
        offset = len(self.trace.events)
        raw = None
        try:
            raw = task()
            item.update(status="ok", value=transform(raw))
            if want is not UNSET and item["value"] != want:
                item["status"] = "bad_value"
            if reject:
                item["status"] = "unexpected_success"
            json.dumps(item)
        except MilvusException as e:
            item.update(status="error", code=int(e.code))
            # Only coarse-grained, known service diagnostics may enter the report.
            notes = {
                "RLS is not supported": "row_policy_unsupported",
                "requires StorageV3": "requires_storage_v3",
                "unimp:": "service_unavailable",
                "CalcDistance deprecated": "deprecated",
                "no longer supported": "deprecated",
                "not support alter BM25": "bm25_alter_unsupported",
                "not an external collection": "not_external",
                "function not found": "missing_function",
                "refresh job 1 not found": "missing_refresh_job",
            }
            for fragment, kind in notes.items():
                if fragment in str(e.message):
                    item["reason_class"] = kind
                    break
        except grpc.RpcError as e:
            item.update(status="transport", code=e.code().name)
        except Exception as e:
            item.pop("value", None)
            item.update(status="test_error", code=type(e).__name__)
            import traceback

            traceback.print_exc()
        # Ignore retry count but retain each distinct wire result.
        entries = self.trace.events[offset:]
        item["rpc"] = sorted(set(x["name"] for x in entries))
        item["wire"] = sorted(
            set(f"{x['name']}={x.get('code', 'pending')}" for x in entries)
        )
        self.items[name] = item
        with self.path.open("a", encoding="utf8") as out:
            print(json.dumps(item, ensure_ascii=False), file=out)
        print(name, item["status"], item.get("code", ""), flush=True)
        return raw


def raw_api(
    run,
    stub,
    label,
    rpc,
    project=lambda x: None,
    want=UNSET,
    *,
    probe=False,
    reject=False,
    **fields,
):
    method = m.DESCRIPTOR.services_by_name["MilvusService"].methods_by_name[rpc]
    request = GetMessageClass(method.input_type)(**fields)

    def execute():
        response = getattr(stub, rpc)(request, timeout=12)
        status = getattr(
            response, "status", getattr(response, "alter_status", response)
        )
        code = getattr(status, "code", 0) or getattr(status, "error_code", 0)
        if code:
            raise MilvusException(code=int(code), message=status.reason)
        return response

    return run(label, execute, want, transform=project, probe=probe, reject=reject)


def diagnostics(c, stub, run):
    run("health.version", lambda: c.get_server_version(), "3.0.8")
    run("health.empty", lambda: c.list_collections(), [])
    raw_api(run, stub, "health.check", "CheckHealth", lambda x: x.isHealthy, True)
    raw_api(
        run, stub, "health.state", "GetComponentStates", lambda x: x.state.state_code
    )
    raw_api(
        run,
        stub,
        "health.metrics",
        "GetMetrics",
        lambda x: bool(json.loads(x.response)),
        True,
        request=json.dumps({"metric_type": "system_info"}),
    )
    raw_api(run, stub, "health.tso", "AllocTimestamp", lambda x: x.timestamp > 0, True)
    raw_api(
        run,
        stub,
        "health.register",
        "RegisterLink",
        lambda x: bool(x.address),
        probe=True,
    )
    raw_api(
        run,
        stub,
        "health.dummy",
        "Dummy",
        lambda x: bool(x.response),
        probe=True,
        request_type="dummy",
    )
    raw_api(
        run,
        stub,
        "health.transfer_empty",
        "TransferNode",
        probe=True,
        source_resource_group=RG,
        target_resource_group="__default_resource_group",
        num_node=1,
    )
    raw_api(
        run,
        stub,
        "health.loadbalance_unknown",
        "LoadBalance",
        probe=True,
        src_nodeID=1234567,
        dst_nodeIDs=[25789],
        collectionName=MISSING,
    )
    run("health.resources", lambda: c.list_file_resources(), transform=len)
    run(
        "health.replication",
        lambda: c.get_replicate_configuration(timeout=8),
        transform=lambda r: [len(r.clusters), len(r.cross_cluster_topology)],
        probe=True,
    )
    raw_api(
        run,
        stub,
        "health.import_unknown",
        "GetImportState",
        lambda x: x.state,
        probe=True,
        task=1,
    )
    raw_api(
        run,
        stub,
        "health.import_list",
        "ListImportTasks",
        lambda x: len(x.tasks),
        probe=True,
        limit=10,
    )
    raw_api(
        run,
        stub,
        "health.phrase",
        "ComputePhraseMatchSlop",
        lambda x: [list(x.is_match), list(x.slops)],
        analyzer_params='{"type":"standard"}',
        query_text="red fox",
        data_texts=["red fox", "red and fox", "cat"],
    )


def databases(c, run):
    run("database.initial", lambda: sorted(c.list_databases()), ["default"])
    run("database.missing", lambda: c.describe_database("absent_db"), reject=True)
    run("database.create", lambda: c.create_database(DB))
    run("database.verify", lambda: sorted(c.list_databases()), [DB, "default"])
    run("database.describe", lambda: c.describe_database(DB)["name"], DB)
    run(
        "database.set_property",
        lambda: c.alter_database_properties(DB, {"database.max.collections": "3"}),
    )
    run(
        "database.read_property",
        lambda: c.describe_database(DB).get("database.max.collections"),
        "3",
    )
    run(
        "database.drop_property",
        lambda: c.drop_database_properties(DB, ["database.max.collections"]),
    )
    run(
        "database.confirm_unset",
        lambda: c.describe_database(DB).get("database.max.collections"),
        None,
    )
    run("database.select", lambda: c.use_database(DB))
    run(
        "database.create_isolated",
        lambda: c.create_collection(TABLE, dimension=4, consistency_level="Strong"),
    )
    run("database.nonempty_drop", lambda: c.drop_database(DB), reject=True)
    run("database.sees", lambda: c.has_collection(TABLE), True)
    run("database.reset", lambda: c.use_database("default"))
    run("database.hidden", lambda: c.has_collection(TABLE), False)
    run("database.reselect", lambda: c.use_database(DB))
    run("database.cleanup_collection", lambda: c.drop_collection(TABLE))
    run("database.leave", lambda: c.use_database("default"))
    run("database.cleanup", lambda: c.drop_database(DB))
    run("database.final", lambda: c.list_databases(), ["default"])


def collections(c, run):
    s = c.create_schema(auto_id=False, enable_dynamic_field=True)
    s.add_field("id", DataType.INT64, is_primary=True)
    s.add_field("vector", DataType.FLOAT_VECTOR, dim=4)
    s.add_field("score", DataType.INT64)
    s.add_field("note", DataType.VARCHAR, max_length=80, nullable=True)
    run(
        "collection.create",
        lambda: c.create_collection(TABLE, schema=s, consistency_level="Strong"),
    )
    run(
        "collection.conflicting_schema",
        lambda: c.create_collection(TABLE, dimension=8),
        reject=True,
    )
    run("collection.exists", lambda: c.has_collection(TABLE), True)
    run(
        "collection.describe",
        lambda: c.describe_collection(TABLE),
        transform=lambda d: {
            "name": d["collection_name"],
            "auto": d["auto_id"],
            "dynamic": d["enable_dynamic_field"],
            "fields": [
                [f["name"], int(f["type"]), f.get("params", {})] for f in d["fields"]
            ],
        },
    )
    run("collection.missing", lambda: c.describe_collection(MISSING), reject=True)
    run(
        "collection.ttl_set",
        lambda: c.alter_collection_properties(
            TABLE, {"collection.ttl.seconds": "1800"}
        ),
    )
    run(
        "collection.ttl_read",
        lambda: c.describe_collection(TABLE)["properties"].get(
            "collection.ttl.seconds"
        ),
        "1800",
    )
    run(
        "collection.ttl_unset",
        lambda: c.drop_collection_properties(TABLE, ["collection.ttl.seconds"]),
    )
    run(
        "collection.ttl_gone",
        lambda: (
            "collection.ttl.seconds" not in c.describe_collection(TABLE)["properties"]
        ),
        True,
    )
    run(
        "field.alter_length",
        lambda: c.alter_collection_field(TABLE, "note", {"max_length": "120"}),
    )
    run(
        "field.verify_length",
        lambda: int(
            next(
                f for f in c.describe_collection(TABLE)["fields"] if f["name"] == "note"
            )["params"]["max_length"]
        ),
        120,
    )
    run(
        "field.add",
        lambda: c.add_collection_field(TABLE, "added", DataType.INT64, nullable=True),
    )
    run(
        "field.add_duplicate",
        lambda: c.add_collection_field(TABLE, "added", DataType.INT64, nullable=True),
        reject=True,
    )
    run(
        "field.verify",
        lambda: "added" in [f["name"] for f in c.describe_collection(TABLE)["fields"]],
        True,
    )
    run("field.drop", lambda: c.drop_collection_field(TABLE, "added"))
    run(
        "field.gone",
        lambda: "added" in [f["name"] for f in c.describe_collection(TABLE)["fields"]],
        False,
    )
    run("partition.create", lambda: c.create_partition(TABLE, PART))
    run("partition.has", lambda: c.has_partition(TABLE, PART), True)
    run("partition.none", lambda: c.has_partition(TABLE, "absent"), False)
    run("partition.list", lambda: sorted(c.list_partitions(TABLE)), ["_default", PART])
    run(
        "partition.protect_default",
        lambda: c.drop_partition(TABLE, "_default"),
        reject=True,
    )
    run("alias.other", lambda: c.create_collection(ALT, dimension=4))
    run("alias.create", lambda: c.create_alias(TABLE, "adminview"))
    run("alias.describe", lambda: c.describe_alias("adminview"))
    run("alias.list", lambda: sorted(c.list_aliases(TABLE)["aliases"]), ["adminview"])
    run("alias.alter", lambda: c.alter_alias(ALT, "adminview"))
    run("alias.moved", lambda: sorted(c.list_aliases(ALT)["aliases"]), ["adminview"])
    run("alias.drop", lambda: c.drop_alias("adminview"))
    run("alias.gone", lambda: c.describe_alias("adminview"), reject=True)
    run("collection.rename", lambda: c.rename_collection(ALT, "Renamed"))
    run("collection.renamed", lambda: c.has_collection("Renamed"), True)
    run("collection.old_name", lambda: c.has_collection(ALT), False)
    run("collection.drop_renamed", lambda: c.drop_collection("Renamed"))


def indexes(c, stub, run):
    raw_api(
        run,
        stub,
        "collection.batch_describe",
        "BatchDescribeCollection",
        lambda x: len(x.responses),
        1,
        collection_name=[TABLE],
    )
    run("index.load_absent", lambda: c.load_collection(TABLE, timeout=8), reject=True)
    p = c.prepare_index_params()
    p.add_index(
        field_name="vector",
        index_name="vecidx",
        index_type="FLAT",
        metric_type="COSINE",
        params={},
    )
    p.add_index(field_name="score", index_name="scoreidx", index_type="INVERTED")
    run("index.create", lambda: c.create_index(TABLE, p, timeout=35))
    run("index.list", lambda: sorted(c.list_indexes(TABLE)), ["scoreidx", "vecidx"])
    run(
        "index.describe",
        lambda: c.describe_index(TABLE, "vecidx"),
        transform=lambda z: [z[k] for k in ("field_name", "index_type", "metric_type")],
    )
    run(
        "index.modify",
        lambda: c.alter_index_properties(TABLE, "vecidx", {"mmap.enabled": "true"}),
    )
    run(
        "index.verify",
        lambda: str(c.describe_index(TABLE, "vecidx").get("mmap.enabled")).lower(),
        "true",
    )
    run(
        "index.unset",
        lambda: c.drop_index_properties(TABLE, "vecidx", ["mmap.enabled"]),
    )
    run("index.drop_scalar", lambda: c.drop_index(TABLE, "scoreidx"))
    run("index.onlyvector", lambda: c.list_indexes(TABLE), ["vecidx"])
    run("partition.load", lambda: c.load_partitions(TABLE, [PART], timeout=30))
    run(
        "partition.load_state",
        lambda: int(c.get_load_state(TABLE, partition_name=PART)["state"]),
    )
    run("partition.release", lambda: c.release_partitions(TABLE, [PART]))
    run("load.full", lambda: c.load_collection(TABLE, timeout=30))
    run("load.refresh", lambda: c.refresh_load(TABLE, timeout=15))
    run("load.status", lambda: int(c.get_load_state(TABLE)["state"]))
    run("load.replicas", lambda: c.describe_replica(TABLE), transform=len)
    raw_api(
        run,
        stub,
        "load.progress",
        "GetLoadingProgress",
        lambda x: x.progress,
        100,
        collection_name=TABLE,
    )
    raw_api(
        run,
        stub,
        "index.statistics",
        "GetIndexStatistics",
        lambda x: sorted(i.index_name for i in x.index_descriptions),
        collection_name=TABLE,
        index_name="vecidx",
    )
    raw_api(
        run,
        stub,
        "index.state",
        "GetIndexState",
        lambda x: x.state,
        probe=True,
        collection_name=TABLE,
        index_name="vecidx",
        field_name="vector",
    )
    raw_api(
        run,
        stub,
        "index.progress",
        "GetIndexBuildProgress",
        lambda x: x.total_rows,
        probe=True,
        collection_name=TABLE,
        index_name="vecidx",
        field_name="vector",
    )


def writes(c, stub, run):
    rows = [
        dict(
            id=i,
            score=i * 10,
            note="n" + str(i) if i % 2 else None,
            vector=[1.0, float(i), 0.1, 0.0],
            tag="green" if i % 2 else "red",
            meta={"bucket": i % 2},
        )
        for i in range(1, 7)
    ]

    def ids(expr, **kw):
        return sorted(
            int(r["id"])
            for r in c.query(
                TABLE,
                filter=expr,
                output_fields=["id"],
                consistency_level="Strong",
                **kw,
            )
        )

    run("write.insert", lambda: c.insert(TABLE, rows[:4])["insert_count"], 4)
    run(
        "write.partition",
        lambda: c.insert(TABLE, rows[4:], partition_name=PART)["insert_count"],
        2,
    )
    run("write.partition_read", lambda: ids("id>0", partition_names=[PART]), [5, 6])
    run("write.dynamic", lambda: ids('tag == "green"'), [1, 3, 5])
    run("write.nested", lambda: ids('meta["bucket"] == 0'), [2, 4, 6])
    run("write.null", lambda: ids("note IS NULL"), [2, 4, 6])
    run(
        "write.ids", lambda: sorted([r["id"] for r in c.get(TABLE, ids=[2, 4])]), [2, 4]
    )
    run("write.invalid_query", lambda: ids("score >= "), reject=True)
    run(
        "write.missing_partition",
        lambda: c.insert(TABLE, rows[:1], partition_name="absent"),
        reject=True,
    )
    run(
        "write.invalid_dim",
        lambda: c.insert(TABLE, [dict(rows[0], vector=[0.0, 1.0, 0.4])]),
        reject=True,
    )
    run(
        "write.invalid_search",
        lambda: c.search(TABLE, [[0.0, 1.0, 1.0]], limit=1),
        reject=True,
    )
    run(
        "write.filtered_search",
        lambda: [
            r["id"]
            for r in c.search(TABLE, [rows[4]["vector"]], limit=2, filter="score>40")[0]
        ],
        [5, 6],
    )
    run(
        "write.upsert",
        lambda: c.upsert(TABLE, [dict(rows[0], score=99)])["upsert_count"],
        1,
    )
    run("write.upsert_visible", lambda: ids("score==99"), [1])
    run("write.delete", lambda: c.delete(TABLE, filter="id==2")["delete_count"], 1)
    run("write.verify_delete", lambda: ids("id>0"), [1, 3, 4, 5, 6])
    run("write.flush", lambda: c.flush(TABLE, timeout=45))
    run("write.flush_all", lambda: c.flush_all(timeout=30))
    run(
        "write.collection_rows", lambda: int(c.get_collection_stats(TABLE)["row_count"])
    )
    run(
        "write.partition_rows",
        lambda: int(c.get_partition_stats(TABLE, PART)["row_count"]),
        2,
    )
    run("write.loaded_segments", lambda: bool(c.list_loaded_segments(TABLE)))

    def replication():
        channels = stub.DescribeCollection(
            m.DescribeCollectionRequest(collection_name=TABLE), timeout=10
        ).physical_channel_names
        return c.get_replicate_info("absent", channels[0], timeout=8)

    run(
        "health.replication_channel",
        replication,
        transform=lambda x: [x["checkpoint"] is None, x["salvage_checkpoint"] is None],
        probe=True,
    )
    run("write.stored_segments", lambda: bool(c.list_persistent_segments(TABLE)))
    raw_api(
        run,
        stub,
        "index.segments",
        "ListIndexedSegment",
        lambda x: len(x.segmentIDs),
        probe=True,
        collection_name=TABLE,
        index_name="vecidx",
    )
    raw_api(
        run,
        stub,
        "index.segment_data",
        "DescribeSegmentIndexData",
        lambda x: len(x.index_data),
        probe=True,
        collection_name=TABLE,
        index_name="vecidx",
    )


def access(c, stub, run, uri):
    first = "Aa1" + secrets.token_hex(8)
    second = "Bb2" + secrets.token_hex(8)
    run("acl.user_create", lambda: c.create_user(USER, first, description="original"))
    run("acl.user_list", lambda: USER in c.list_users(), True)
    run("acl.user_duplicate", lambda: c.create_user(USER, first), reject=True)
    run("acl.user_change", lambda: c.update_user(USER, "changed"))
    run("acl.password", lambda: c.update_password(USER, first, second))
    for rpc, args in [
        ("AddUserTags", dict(user_name=USER, tags={"site": "test"})),
        ("GetUserTags", dict(user_name=USER)),
        ("ListUsersWithTag", dict(tag_key="site", tag_value="test")),
        ("DeleteUserTags", dict(user_name=USER, tag_keys=["site"])),
    ]:
        raw_api(run, stub, "acl." + rpc, rpc, probe=True, **args)
    run("acl.role_create", lambda: c.create_role(ROLE, description="test role"))
    run("acl.role_update", lambda: c.alter_role(ROLE, "changed role"))
    run("acl.role_exists", lambda: ROLE in c.list_roles(), True)
    run("acl.grant_role", lambda: c.grant_role(USER, ROLE))
    run(
        "acl.user_verify",
        lambda: c.describe_user(USER),
        transform=lambda d: [d["description"], sorted(d["roles"])],
    )
    run(
        "acl.anonymous_grant",
        lambda: c.grant_privilege_v2(ROLE, "Search", TABLE, db_name="default"),
        reject=True,
    )
    # Both disposable services have authorization disabled. Exercise SDK grantor
    # metadata from the fixture account, never a pre-existing identity.
    named = MilvusClient(uri, user=USER, password=second, timeout=15)
    run(
        "acl.grant_legacy",
        lambda: named.grant_privilege(
            ROLE, "Collection", "Search", TABLE, db_name="default"
        ),
    )
    run(
        "acl.revoke_legacy",
        lambda: named.revoke_privilege(
            ROLE, "Collection", "Search", TABLE, db_name="default"
        ),
    )
    run(
        "acl.grant",
        lambda: named.grant_privilege_v2(ROLE, "Query", TABLE, db_name="default"),
    )
    run(
        "acl.role_verify",
        lambda: c.describe_role(ROLE, db_name="default"),
        transform=lambda x: [x["description"], len(x["privileges"])],
    )
    run("acl.group_create", lambda: c.create_privilege_group(GROUP))
    run("acl.group_add", lambda: c.add_privileges_to_group(GROUP, ["Search", "Query"]))
    run(
        "acl.group_list",
        lambda: [
            sorted(i["privileges"])
            for i in c.list_privilege_groups()
            if i["privilege_group"] == GROUP
        ],
        [["Query", "Search"]],
    )
    run("acl.group_remove", lambda: c.remove_privileges_from_group(GROUP, ["Search"]))
    run("acl.group_drop", lambda: c.drop_privilege_group(GROUP))
    run(
        "rls.create",
        lambda: c.create_row_policy(
            TABLE, "positive", "permissive", ["query"], using_expr="score > 0"
        ),
        probe=True,
    )
    run(
        "rls.update",
        lambda: c.update_row_policy(
            TABLE, "positive", "restrictive", ["query"], using_expr="score > 10"
        ),
        probe=True,
    )
    run(
        "rls.list",
        lambda: [p["using_expr"] for p in c.list_row_policies(TABLE)],
        probe=True,
    )
    run(
        "rls.set",
        lambda: c.set_rls_principal_tags(TABLE, USER, {"dept": "admin"}),
        probe=True,
    )
    run("rls.get", lambda: c.get_rls_principal_tags(TABLE, USER), probe=True)
    run(
        "rls.principals",
        lambda: c.list_rls_principals(TABLE),
        probe=True,
        transform=lambda x: len(x),
    )
    run(
        "rls.unset",
        lambda: c.delete_rls_principal_tags(TABLE, USER, ["dept"]),
        probe=True,
    )
    run("rls.drop", lambda: c.drop_row_policy(TABLE, "positive"), probe=True)
    raw_api(
        run,
        stub,
        "acl.backup",
        "BackupRBAC",
        lambda x: [
            len(x.RBAC_meta.users),
            len(x.RBAC_meta.roles),
            len(x.RBAC_meta.grants),
        ],
        probe=True,
    )
    run(
        "acl.revoke",
        lambda: named.revoke_privilege_v2(ROLE, "Query", TABLE, db_name="default"),
    )
    named.close()
    run("acl.role_revoke", lambda: c.revoke_role(USER, ROLE))
    run("acl.role_drop", lambda: c.drop_role(ROLE))
    run("acl.user_drop", lambda: c.drop_user(USER))
    run("acl.user_final", lambda: USER in c.list_users(), False)
    run("acl.role_final", lambda: ROLE in c.list_roles(), False)
    restore_role = "freshrestorerole"
    raw_api(
        run,
        stub,
        "acl.restore_role",
        "RestoreRBAC",
        RBAC_meta=m.RBACMeta(roles=[m.RoleEntity(name=restore_role)]),
    )
    run("acl.restore_seen", lambda: restore_role in c.list_roles(), True)
    run("acl.restore_cleanup", lambda: c.drop_role(restore_role))


def resources(c, run):
    run("resource.initial", lambda: sorted(c.list_resource_groups()))
    run("resource.create", lambda: c.create_resource_group(RG))
    run("resource.has", lambda: RG in c.list_resource_groups(), True)
    run("resource.duplicate", lambda: c.create_resource_group(RG))
    run(
        "resource.describe",
        lambda: c.describe_resource_group(RG),
        transform=lambda r: [r.name, r.num_available_node],
    )
    run(
        "resource.update",
        lambda: c.update_resource_groups(
            {
                RG: rg_pb2.ResourceGroupConfig(
                    requests=rg_pb2.ResourceGroupLimit(node_num=0),
                    limits=rg_pb2.ResourceGroupLimit(node_num=0),
                )
            }
        ),
    )
    run(
        "resource.transfer_none",
        lambda: c.transfer_replica(
            RG, "__default_resource_group", TABLE, 1, timeout=10
        ),
        reject=True,
    )
    run("resource.drop", lambda: c.drop_resource_group(RG))
    run("resource.gone", lambda: RG in c.list_resource_groups(), False)
    run(
        "resource.unknown",
        lambda: c.describe_resource_group("absent_group"),
        reject=True,
    )


def maintenance(c, run):
    snap = "adminsnapshot"
    run(
        "snapshot.new",
        lambda: c.create_snapshot(
            snap, TABLE, description="admin snapshot", timeout=30
        ),
    )
    run("snapshot.exists", lambda: snap in c.list_snapshots(TABLE), True)
    run(
        "snapshot.describe",
        lambda: c.describe_snapshot(snap, TABLE),
        transform=lambda z: [
            z.name,
            z.description,
            z.collection_name,
            sorted(z.partition_names),
        ],
    )
    pin = run(
        "snapshot.pin",
        lambda: c.pin_snapshot_data(snap, TABLE, ttl_seconds=120),
        True,
        transform=lambda n: n > 0,
    )
    run("snapshot.unpin", lambda: c.unpin_snapshot_data(pin or 1))
    restored = "AdminRestored"
    job = run(
        "snapshot.restore",
        lambda: c.restore_snapshot(snap, TABLE, restored, timeout=45),
        True,
        transform=lambda n: n > 0,
    )
    if job is not None:
        run("snapshot.wait", lambda: suite.wait_restore(c, job))
        run("snapshot.load", lambda: c.load_collection(restored, timeout=35))
        run(
            "snapshot.data",
            lambda: sorted(
                [
                    row["id"]
                    for row in c.query(
                        restored,
                        filter="id>0",
                        output_fields=["id"],
                        consistency_level="Strong",
                    )
                ]
            ),
            [1, 3, 4, 5, 6],
        )
        run("snapshot.cleanup", lambda: c.drop_collection(restored))
    run("snapshot.jobs", lambda: c.list_restore_snapshot_jobs(), transform=len)
    run("snapshot.drop", lambda: c.drop_snapshot(snap, TABLE))
    run("snapshot.removed", lambda: snap in c.list_snapshots(TABLE), False)
    run(
        "external.jobs",
        lambda: c.list_refresh_external_collection_jobs(TABLE),
        probe=True,
        transform=len,
    )
    run(
        "external.progress_missing",
        lambda: c.get_refresh_external_collection_progress(1),
        probe=True,
        transform=lambda x: sorted(x),
    )
    run(
        "external.refresh_regular",
        lambda: c.refresh_external_collection(TABLE, timeout=8),
        reject=True,
    )
    job = run(
        "maintenance.compact",
        lambda: c.compact(TABLE, timeout=20),
        True,
        transform=lambda j: j > 0,
    )
    run(
        "maintenance.plans",
        lambda: c.get_compaction_plans(job or 1),
        transform=lambda p: p is not None,
    )
    run(
        "maintenance.state",
        lambda: c.get_compaction_state(job or 1),
        transform=lambda z: z in ("Executing", "Completed"),
    )
    run(
        "maintenance.tasks",
        lambda: c.list_compaction_tasks(TABLE),
        transform=lambda x: x is not None,
    )
    run("maintenance.release", lambda: c.release_collection(TABLE))
    run("maintenance.truncate", lambda: c.truncate_collection(TABLE, timeout=20))
    run("maintenance.load", lambda: c.load_collection(TABLE, timeout=30))
    run(
        "maintenance.empty",
        lambda: c.query(
            TABLE, filter="id>0", output_fields=["id"], consistency_level="Strong"
        ),
        [],
    )
    run("maintenance.release_again", lambda: c.release_collection(TABLE))
    run("maintenance.drop_partition", lambda: c.drop_partition(TABLE, PART))
    run("maintenance.partition_gone", lambda: c.has_partition(TABLE, PART), False)
    run("maintenance.drop_index", lambda: c.drop_index(TABLE, "vecidx"))
    run("maintenance.drop_table", lambda: c.drop_collection(TABLE))
    run("maintenance.done", lambda: c.list_collections(), [])


def additional(c, stub, store, run):
    vec = m.VectorsArray(data_array={"dim": 2, "float_vector": {"data": [1.0, 2.0]}})
    raw_api(
        run,
        stub,
        "health.distance",
        "CalcDistance",
        probe=True,
        op_left=vec,
        op_right=vec,
        params=[common_pb2.KeyValuePair(key="metric", value="L2")],
    )
    raw_api(
        run,
        stub,
        "health.manifest_missing",
        "BatchUpdateManifest",
        probe=True,
        collection_name=MISSING,
        field_names=["missing"],
    )
    raw_api(
        run,
        stub,
        "health.export_missing",
        "GetExportSnapshotState",
        probe=True,
        job_id=1,
    )
    ttl = "Expiry"
    run(
        "expiry.create",
        lambda: c.create_collection(
            ttl,
            dimension=4,
            consistency_level="Strong",
            properties={"collection.ttl.seconds": 4},
        ),
    )
    run(
        "expiry.insert",
        lambda: c.insert(ttl, [dict(id=7, vector=[1.0, 2.0, 3.0, 4.0])])[
            "insert_count"
        ],
        1,
    )

    def read():
        return [
            r["id"]
            for r in c.get(
                ttl, ids=[7], output_fields=["id"], consistency_level="Strong"
            )
        ]

    run("expiry.visible", read, [7])

    def wait_expiry():
        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            time.sleep(0.5)
            if not read():
                return True
        return False

    run("expiry.expired", wait_expiry, True)
    run("expiry.drop", lambda: c.drop_collection(ttl))
    name = "BulkAdmin"
    run(
        "bulk.create",
        lambda: c.create_collection(name, dimension=4, consistency_level="Strong"),
    )
    for rpc in [
        "CreateNamespace",
        "HasNamespace",
        "DescribeNamespace",
        "ListNamespaces",
        "GetNamespaceStats",
        "DropNamespace",
    ]:
        params = dict(collection_name=name)
        if rpc != "ListNamespaces":
            params["namespace_name"] = "admin_test"
        raw_api(run, stub, "namespace." + rpc, rpc, probe=True, **params)
    raw_api(
        run,
        stub,
        "health.prewarm",
        "Prewarm",
        probe=True,
        collection_name=name,
        ttl_seconds=10,
    )
    raw_api(
        run, stub, "health.prewarm_task", "DescribePrewarmTask", probe=True, taskID="1"
    )
    raw_api(
        run,
        stub,
        "health.export_invalid",
        "ExportSnapshot",
        probe=True,
        collection_name=MISSING,
        name="unknown",
    )
    raw_api(
        run,
        stub,
        "health.restore_invalid",
        "RestoreExternalSnapshot",
        probe=True,
        target_collection_name="ExternalMissing",
    )
    key = "files/admin_import/rows.json"
    data = json.dumps(
        {"rows": [dict(id=i, vector=[1.0, 2.0, 3.0, float(i)]) for i in range(10)]}
    ).encode()
    store.put_object(targets.BUCKET, key, io.BytesIO(data), len(data))
    try:
        job = raw_api(
            run,
            stub,
            "bulk.submit",
            "Import",
            lambda x: len(x.tasks),
            1,
            files=[key],
            collection_name=name,
            partition_name="_default",
            row_based=True,
        )

        def wait():
            deadline = time.monotonic() + 95
            while time.monotonic() < deadline:
                r = stub.GetImportState(
                    m.GetImportStateRequest(task=job.tasks[0]), timeout=12
                )
                if r.status.code:
                    raise MilvusException(code=r.status.code, message="import status")
                if r.state == common_pb2.ImportCompleted:
                    return [True, r.row_count]
                if r.state == common_pb2.ImportFailed:
                    return [False, r.row_count]
                time.sleep(0.7)
            return ["wait_timeout", 0]

        run("bulk.completed", wait, [True, 10])

        def wait_ids():
            start = time.monotonic()
            while True:
                ids = sorted(
                    r["id"]
                    for r in c.query(
                        name,
                        filter="id>=0",
                        output_fields=["id"],
                        consistency_level="Strong",
                    )
                )
                elapsed = time.monotonic() - start
                print("bulk.visibility", round(elapsed, 3), ids, flush=True)
                if ids == list(range(10)) or elapsed >= 35:
                    return ids
                time.sleep(0.5)

        run("bulk.get_ids", wait_ids, list(range(10)))
        run("bulk.drop", lambda: c.drop_collection(name))
    finally:
        store.remove_object(targets.BUCKET, key)


def file_resources(c, store, run):
    key = "files/file_resource/test_dictionary.txt"
    content = b"milvus\nstandalone\n"
    store.put_object(targets.BUCKET, key, io.BytesIO(content), len(content))
    try:
        run("file.add", lambda: c.add_file_resource("test_dict", key, timeout=20))
        run(
            "file.verify",
            lambda: [z.name for z in c.list_file_resources()],
            ["test_dict"],
        )
        run("file.remove", lambda: c.remove_file_resource("test_dict", timeout=25))
        run("file.gone", lambda: len(c.list_file_resources()), 0)
    finally:
        store.remove_object(targets.BUCKET, key)


def schema_evolution(c, stub, run):
    col = "Evolve"
    s = c.create_schema(auto_id=False, enable_dynamic_field=False)
    s.add_field("id", DataType.INT64, is_primary=True)
    s.add_field("vector", DataType.FLOAT_VECTOR, dim=4)
    s.add_field("text", DataType.VARCHAR, max_length=96, enable_analyzer=True)
    run("evolve.create", lambda: c.create_collection(col, schema=s))
    raw_api(
        run,
        stub,
        "evolve.has",
        "HasCollection",
        lambda x: x.value,
        True,
        collection_name=col,
    )
    wire = Prepare.add_collection_field_request(
        col, c.create_field_schema("raw_added", DataType.INT64, nullable=True)
    )
    raw_api(
        run,
        stub,
        "evolve.add_wire",
        "AddCollectionField",
        collection_name=col,
        schema=wire.schema,
    )
    run(
        "evolve.add_verify",
        lambda: (
            "raw_added" in [x["name"] for x in c.describe_collection(col)["fields"]]
        ),
        True,
    )
    st = c.create_struct_field_schema()
    st.add_field("score", DataType.INT64)
    st.add_field("word", DataType.VARCHAR, max_length=32)
    run(
        "evolve.struct",
        lambda: c.add_collection_struct_field(
            col, "events", st, max_capacity=4, nullable=True
        ),
    )
    func = Function("bm25", FunctionType.BM25, ["text"], ["sparse"])
    fld = c.create_field_schema("sparse", DataType.SPARSE_FLOAT_VECTOR)
    idx = c.prepare_index_params()
    idx.add_index(
        "sparse",
        index_name="sparse_idx",
        index_type="SPARSE_INVERTED_INDEX",
        metric_type="BM25",
    )
    run(
        "evolve.function_add",
        lambda: c.add_function_field(col, fld, func, idx, timeout=30),
        probe=True,
    )
    run("evolve.legacy_add", lambda: c.add_collection_function(col, func), reject=True)
    run(
        "evolve.legacy_drop",
        lambda: c.drop_collection_function(col, "bm25"),
        reject=True,
    )
    run(
        "evolve.legacy_change",
        lambda: c.alter_collection_function(col, "bm25", func),
        reject=True,
    )
    run(
        "evolve.function_drop",
        lambda: c.drop_function_field(col, "bm25", timeout=20),
        probe=True,
    )
    run("evolve.remove", lambda: c.drop_collection(col))


@contextmanager
def private_local(folder):
    assert os.environ.get("ADMIN_ISOLATED") == "yes"
    assert os.getpid() == 1 and [i[1] for i in socket.if_nameindex()] == ["lo"]
    with BINARY.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == ENGINE
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        env = dict(
            HOME=tmp,
            PATH="/usr/bin:/bin",
            TMPDIR=tmp,
            GOMAXPROCS="2",
            OMP_NUM_THREADS="2",
        )

        def cli(*args):
            return subprocess.check_output(
                [BINARY, *args], cwd=tmp, env=env, text=True, timeout=145
            )

        cli()
        try:
            status = json.loads(cli("status", "--json"))
            assert status["ready"] and status["version"] == "3.0.8"
            cfg = json.loads((Path(tmp) / ".milvus/data/instance.json").read_text())
            store = Minio(
                "127.0.0.1:" + str(cfg["s3_port"]),
                access_key=cfg["access_key"],
                secret_key=cfg["secret_key"],
                secure=False,
                region="us-east-1",
            )
            assert store.bucket_exists(targets.BUCKET)
            yield "http://127.0.0.1:19530", store
        finally:
            cli("stop")


@contextmanager
def private_compose():
    base = targets.services
    image = subprocess.check_output(
        ["docker", "image", "inspect", targets.MILVUS, "--format", "{{.Id}}"], text=True
    ).strip()
    assert image == IMAGE

    def offline(key, secret):
        entry, spec = base(key, secret)
        spec[entry]["environment"]["AWS_EC2_METADATA_DISABLED"] = "true"
        spec["minio"]["environment"]["MINIO_UPDATE"] = "off"
        return entry, spec

    with (
        patch.object(targets, "services", offline),
        targets.target(default_mq=True) as (uri, store),
    ):
        yield uri, store


def collect(mode, folder):
    method = private_local(folder) if mode == "local" else private_compose()
    trace = Trace()
    mkchannel = grpc.insecure_channel

    def intercept(*args, **kwargs):
        return grpc.intercept_channel(mkchannel(*args, **kwargs), trace)

    run = Cases(trace, folder / (mode + ".jsonl"))
    with method as (uri, store), patch.object(grpc, "insecure_channel", intercept):
        assert uri.startswith("http://127.0.0.1:")
        with (
            closing(MilvusClient(uri, timeout=20)) as c,
            grpc.insecure_channel(uri[7:]) as channel,
        ):
            stub = g.MilvusServiceStub(channel)
            assert c.get_server_version() == "3.0.8" and not c.list_collections()
            diagnostics(c, stub, run)
            databases(c, run)
            collections(c, run)
            indexes(c, stub, run)
            writes(c, stub, run)
            resources(c, run)
            access(c, stub, run, uri)
            maintenance(c, run)
            file_resources(c, store, run)
            schema_evolution(c, stub, run)
            additional(c, stub, store, run)
    result = dict(
        source=mode,
        identifier=ENGINE if mode == "local" else IMAGE,
        version="3.0.8",
        sdk=__version__,
        cases=run.items,
        wire=trace.events,
    )
    (folder / (mode + ".json")).write_text(json.dumps(result, indent=2) + "\n")


def compare(folder):
    left, r = [
        json.loads((folder / (mode + ".json")).read_text())
        for mode in ("local", "compose")
    ]
    assert (
        left["version"] == r["version"] == "3.0.8"
        and left["sdk"] == r["sdk"] == "3.0.7"
    )
    assert left["identifier"] == ENGINE and r["identifier"] == IMAGE
    cases = []
    absent = {"status": "missing", "rpc": [], "wire": []}
    for name in dict.fromkeys([*left["cases"], *r["cases"]]):
        a = left["cases"].get(name, absent)
        b = r["cases"].get(name, absent)

        def facts(o):
            return {
                k: o[k] for k in ("status", "code", "value", "reason_class") if k in o
            }

        if a is absent or b is absent:
            verdict = "difference"
        elif (
            "test_error" in (a["status"], b["status"])
            or not a["rpc"]
            or not b["rpc"]
            or any(v.endswith("=pending") for v in a["wire"] + b["wire"])
        ):
            verdict = "test_error"
        elif facts(a) != facts(b) or a["wire"] != b["wire"]:
            verdict = "difference"
        elif a["status"] == "ok":
            verdict = "equal_success"
        elif a["status"] == "error" and a["intent"] == "negative":
            verdict = "equal_rejection"
        elif a["status"] == "error" and a["intent"] == "probe":
            verdict = "equal_probe_error"
        elif (
            a["intent"] == "probe"
            and a["status"] == "transport"
            and a["code"] == "UNIMPLEMENTED"
        ):
            verdict = "equal_unimplemented"
        else:
            verdict = "both_unexpected"
        cases.append(
            dict(
                case=name,
                intent=b["intent"] if a is absent else a["intent"],
                verdict=verdict,
                local=facts(a),
                compose=facts(b),
                local_rpc=a["rpc"],
                compose_rpc=b["rpc"],
                local_wire=a["wire"],
                compose_wire=b["wire"],
            )
        )
    counts = dict(Counter(x["verdict"] for x in cases))
    rpc = {d["source"]: sorted(set(x["name"] for x in d["wire"])) for d in (left, r)}
    print(
        "Comparisons",
        len(cases),
        counts,
        "RPCs per fixture",
        {n: len(x) for n, x in rpc.items()},
    )
    coverage_ok = (
        len(cases) >= 234
        and min(map(len, rpc.values())) >= 143
        and rpc["local"] == rpc["compose"]
    )
    obj = dict(
        run=folder.name,
        coverage_ok=coverage_ok,
        sdk=left["sdk"],
        version=left["version"],
        engine=ENGINE,
        image=IMAGE,
        total=len(cases),
        counts=counts,
        rpc=rpc,
        cases=cases,
    )
    (folder / "summary.json").write_text(json.dumps(obj, indent=2) + "\n")
    with (folder / "cases.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(cases[0]))
        w.writeheader()
        for row in cases:
            w.writerow(
                {
                    k: json.dumps(v, sort_keys=True)
                    if isinstance(v, (dict, list))
                    else v
                    for k, v in row.items()
                }
            )
    for k in ("summary.json", "cases.csv"):
        p = folder.parent / f".{folder.name}-{k}"
        p.write_bytes((folder / k).read_bytes())
        p.replace(folder.parent / k)
    if not coverage_ok or set(counts) & {"test_error", "both_unexpected", "difference"}:
        sys.exit(2)


if __name__ == "__main__":
    mode = sys.argv[1]
    folder = Path(sys.argv[2]).resolve()
    assert (
        folder.is_dir() and folder.name.startswith("run-") and folder.parent != folder
    )
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    logging.disable(logging.CRITICAL)
    if mode == "compare":
        compare(folder)
    elif mode in ("local", "compose"):
        collect(mode, folder)
    else:
        raise SystemExit("Use run.sh")
