"""Check authentication and collection-scoped grants using generated users in each empty fixture."""

import base64
import json
import secrets
import sys
from collections import Counter
from contextlib import closing
from unittest.mock import patch

import check as admin
import grpc
from pymilvus import MilvusClient, __version__
from pymilvus.grpc_gen import milvus_pb2 as m
from pymilvus.grpc_gen import milvus_pb2_grpc as g


def exercise(uri, pw, rest, folder, mode):
    table, second = "AuthRead", "AuthOther"
    role = "limitedreader"
    users = {
        "root": pw,
        "reader": "Z1" + secrets.token_hex(8),
        "other": "Z2" + secrets.token_hex(8),
    }
    trace = admin.Trace()
    channel = grpc.insecure_channel

    def hooked(*args, **kwargs):
        return grpc.intercept_channel(channel(*args, **kwargs), trace)

    items = {}

    def case(label, call, expected):
        pos = len(trace.events)
        try:
            value = call()
        except grpc.RpcError as exc:
            value = exc.code().name
        except Exception as exc:
            value = type(exc).__name__
        wire = sorted(
            set(f"{e['name']}={e.get('code', 'pending')}" for e in trace.events[pos:])
        )
        item = dict(value=value, expected=expected, wire=wire, passed=value == expected)
        assert label not in items
        items[label] = item
        print(label, item, flush=True)
        with (folder / (mode + ".jsonl")).open("a") as log:
            print(json.dumps(dict(case=label, **item)), file=log)

    with (
        patch.object(grpc, "insecure_channel", hooked),
        closing(MilvusClient(uri, user="root", password=pw, timeout=15)) as root,
        grpc.insecure_channel(uri[7:]) as conn,
    ):
        assert root.get_server_version() == "3.0.8" and root.list_collections() == []
        stub = g.MilvusServiceStub(conn)

        def request(user, collection=table, delete=False):
            meta = []
            if user:
                token = base64.b64encode((user + ":" + users[user]).encode()).decode()
                meta = [("authorization", token)]
            kw = dict(collection_name=collection, db_name="default", expr="id in [7]")
            if delete:
                response = stub.Delete(m.DeleteRequest(**kw), metadata=meta, timeout=8)
            else:
                response = stub.Query(
                    m.QueryRequest(**kw, output_fields=["id"]), metadata=meta, timeout=8
                )
            if response.status.code or response.status.error_code:
                return response.status.code or response.status.error_code
            if delete:
                return response.delete_cnt
            return sorted(
                v
                for f in response.fields_data
                if f.field_name == "id"
                for v in f.scalars.long_data.data
            )

        def http(user="", password=""):
            status, x = rest(uri, user, password)
            return [status, x.get("code")]

        case("rest.anonymous", lambda: http(), [401, 1800])
        case("rest.root", lambda: http("root", pw), [200, 0])
        for name in (table, second):
            case(
                "create." + name,
                lambda: root.create_collection(
                    name, dimension=4, consistency_level="Strong"
                ),
                None,
            )
            case(
                "seed." + name,
                lambda: root.insert(name, [dict(id=7, vector=[1.0, 0.0, 0.0, 1.0])])[
                    "insert_count"
                ],
                1,
            )
        case("grpc.anonymous", lambda: request(""), "UNAUTHENTICATED")
        case("grpc.root", lambda: request("root"), [7])
        for user in ("reader", "other"):
            case("create." + user, lambda: root.create_user(user, users[user]), None)
        denied = "PERMISSION_DENIED"
        case("grant.before", lambda: request("reader"), denied)
        case("role.create", lambda: root.create_role(role), None)
        case("role.give", lambda: root.grant_role("reader", role), None)
        case("grant.emptyrole", lambda: request("reader"), denied)
        case(
            "grant.query",
            lambda: root.grant_privilege_v2(role, "Query", table, db_name="default"),
            None,
        )
        case("grant.read", lambda: request("reader"), [7])
        case("grant.other_table", lambda: request("reader", second), denied)
        case("grant.other_user", lambda: request("other"), denied)
        case("grant.delete", lambda: request("reader", delete=True), denied)
        case("grant.preserved", lambda: request("root"), [7])
        case(
            "grant.revoke",
            lambda: root.revoke_privilege_v2(role, "Query", table, db_name="default"),
            None,
        )
        case("grant.revoked", lambda: request("reader"), denied)
        case(
            "grant.reissue",
            lambda: root.grant_privilege_v2(role, "Query", table, db_name="default"),
            None,
        )
        case("grant.again", lambda: request("reader"), [7])
        case("role.remove", lambda: root.revoke_role("reader", role), None)
        case("role.revoked", lambda: request("reader"), denied)
        case("root.final", lambda: request("root"), [7])
    return dict(cases=items, wire=trace.events, sdk=__version__, source=mode)


def compare(folder):
    pair = {
        s: json.loads((folder / (s + ".json")).read_text())
        for s in ("local", "compose")
    }
    left, right = pair.values()
    assert left["sdk"] == right["sdk"] == "3.0.7"
    assert left["source"] == "local" and right["source"] == "compose"
    cases = []
    for name in dict.fromkeys([*left["cases"], *right["cases"]]):
        values = {side: obj["cases"].get(name) for side, obj in pair.items()}
        a, b = values.values()
        expected = (a or b)["expected"]
        negative = expected in ("UNAUTHENTICATED", "PERMISSION_DENIED", [401, 1800])
        verdict = "difference"
        if a == b:
            if not a["passed"] or a["value"] != expected:
                verdict = "both_unexpected"
            elif not name.startswith("rest.") and (
                not a["wire"] or any(t.endswith("=pending") for t in a["wire"])
            ):
                verdict = "test_error"
            else:
                verdict = "equal_rejection" if negative else "equal_success"
        item = dict(
            case=name,
            intent="negative" if negative else "positive",
            expected=expected,
            verdict=verdict,
        )
        for side, val in values.items():
            wire = val["wire"] if val else []
            item[side + "_wire"] = wire
            item[side + "_rpc"] = sorted(set(t.split("=")[0] for t in wire))
            item[side] = (
                dict(status="missing")
                if val is None
                else dict(
                    status="error"
                    if val["value"]
                    in ("UNAUTHENTICATED", "PERMISSION_DENIED", [401, 1800])
                    else "ok",
                    value=val["value"],
                )
            )
        cases.append(item)
    rpc = {s: sorted(set(t["name"] for t in obj["wire"])) for s, obj in pair.items()}
    counts = dict(Counter(t["verdict"] for t in cases))
    cli = left["cli"]
    if (folder / "http_codes.json").exists():
        cli["http_sample"] = json.loads((folder / "http_codes.json").read_text())
    auth_ok = (
        counts == dict(equal_success=18, equal_rejection=9)
        and rpc["local"] == rpc["compose"]
    )
    cli_ok = (
        cli["start"]["exit"] == 0
        and cli["start"]["ready"]
        and cli["status"]["ready"]
        and cli["stop_exit"] == 0
    )
    env_ok = (
        cli["env_override"]["anonymous_status"] == 401
        and cli["env_override"]["anonymous_code"] == 1800
        and cli["env_override"]["authenticated"] == [200, 0]
        and cli["env_override"]["restart_anonymous"] == [401, 1800]
        and cli["env_override"]["restart_root"] == [200, 0]
    )
    report = dict(
        run=folder.name,
        sdk=left["sdk"],
        version="3.0.8",
        engine=admin.ENGINE,
        image=admin.IMAGE,
        total=len(cases),
        counts=counts,
        rpc=rpc,
        cases=cases,
        cli=cli,
        auth_ok=auth_ok,
        cli_ok=cli_ok,
        env_override_effective=env_ok,
    )
    print(
        "auth",
        counts,
        "auth_ok",
        auth_ok,
        "cli_ok",
        cli_ok,
        "env_override_effective",
        env_ok,
    )
    (folder / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    temp = folder.parent / ("." + folder.name + "-summary.json")
    temp.write_bytes((folder / "summary.json").read_bytes())
    temp.replace(folder.parent / "summary.json")
    if not auth_ok or not cli_ok or not env_ok:
        sys.exit(2)
