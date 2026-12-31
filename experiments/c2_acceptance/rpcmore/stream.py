"""Run CDC only between freshly created, disposable members of one test pair."""

import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import grpc
from admin.check import targets
from compare import differences
from pair import save
from pymilvus import MilvusClient
from pymilvus.grpc_gen import milvus_pb2 as m
from pymilvus.grpc_gen.milvus_pb2_grpc import MilvusServiceStub

RPC = "CreateReplicateStream"
SCOPE = "Transfer an unchanged native WAL slice over gRPC to a second instance. Verify DDL, each acknowledgement timestamp, the target checkpoint and the exact returned primary key and vector."


@contextmanager
def member(folder, name, port):
    assert os.getpid() == 1 and [i[1] for i in socket.if_nameindex()] == ["lo"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        env = dict(
            HOME=tmp,
            PATH="/usr/bin:/bin",
            TMPDIR=tmp,
            MILVUS_LOCAL_PORT=str(port),
            GOMAXPROCS="2",
            OMP_NUM_THREADS="2",
        )

        def cli(*args):
            return json.loads(
                subprocess.check_output(
                    [Path(os.environ["C2_BINARY"]), *args, "--json"],
                    env=env,
                    cwd=tmp,
                    timeout=130,
                )
            )

        cli("status")
        path = Path(tmp) / ".milvus/current/configs/user.yaml"
        assert path.resolve().is_relative_to(tmp)
        path.write_text(f"msgChannel:\n  chanNamePrefix:\n    cluster: {name}\n")
        try:
            start = cli()
            assert start["ready"] and start["uri"] == f"http://127.0.0.1:{port}"
            yield start["uri"]
        finally:
            cli("stop")


@contextmanager
def twins_local(folder):
    with (
        member(folder, "localsrc", 19530) as source,
        member(folder, "localdst", 19531) as target,
    ):
        yield (source, target), (source, target)


@contextmanager
def twins_compose(folder):
    spec = {}
    project = "milvus-local-cdc-" + secrets.token_hex(8)

    def compose(*args):
        return subprocess.check_output(
            ["docker", "compose", "--project-name", project, "-f", "-", *args],
            input=json.dumps(dict(services=spec)),
            text=True,
            timeout=120,
        ).strip()

    for name in ["localsrc", "localdst"]:
        entry, service = targets.services(
            "cdc" + secrets.token_hex(6), secrets.token_hex(16)
        )
        etcd = name + "etcd"
        minio = name + "store"
        service[entry]["depends_on"] = [etcd, minio]
        env = service[entry]["environment"]
        for k in ["MQ_TYPE", "WOODPECKER_STORAGE_TYPE"]:
            env.pop(k)
        env.update(
            MSGCHANNEL_CHANNAMEPREFIX_CLUSTER=name,
            ETCD_ENDPOINTS=etcd + ":2379",
            MINIO_ADDRESS=minio + ":9000",
            AWS_EC2_METADATA_DISABLED="true",
        )
        service["minio"]["environment"]["MINIO_UPDATE"] = "off"
        del service["minio"]["ports"]
        service["etcd"]["command"] = [
            s.replace("http://etcd:", "http://" + etcd + ":")
            for s in service["etcd"]["command"]
        ]
        spec.update(
            {etcd: service["etcd"], minio: service["minio"], name: service[entry]}
        )
    try:
        compose("up", "-d", "--pull", "never", "--no-build")
        host = []
        for n in ["localsrc", "localdst"]:
            address = "http://" + compose("port", n, "19530")
            assert urlsplit(address).hostname == "127.0.0.1"
            for _ in range(45):
                try:
                    if targets.post(address, "collections/list", timeout=2) == []:
                        break
                except (OSError, RuntimeError):
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("compose")
            assert "[configKey=mqtype] [value=rocksmq]" in compose(
                "logs", "--no-color", n
            )
            host.append(address)
        yield host, ["http://localsrc:19530", "http://localdst:19530"]
    finally:
        compose("down", "--volumes", "--timeout", "20")


def run(mode, folder):
    factory = twins_local if mode == "local" else twins_compose
    with factory(folder) as (addresses, peers), ExitStack() as stack:
        clients = [
            stack.enter_context(closing(MilvusClient(uri, timeout=15)))
            for uri in addresses
        ]
        assert all(
            c.get_server_version() == "3.0.8" and not c.list_collections()
            for c in clients
        )
        upstream, downstream = clients
        stubs = [
            MilvusServiceStub(
                stack.enter_context(grpc.insecure_channel(urlsplit(uri).netloc))
            )
            for uri in addresses
        ]
        config = dict(
            clusters=[
                dict(
                    cluster_id=name,
                    connection_param=dict(uri=uri),
                    pchannels=[name + "-rootcoord-dml_" + str(i) for i in range(16)],
                )
                for name, uri in zip(["localsrc", "localdst"], peers)
            ],
            cross_cluster_topology=[
                dict(source_cluster_id="localsrc", target_cluster_id="localdst")
            ],
        )

        def update(stub):
            res = stub.UpdateReplicateConfiguration(
                m.UpdateReplicateConfigurationRequest(replicate_configuration=config),
                timeout=40,
            )
            print("configured", res.code, res.reason[:128])
            return res.code

        with ThreadPoolExecutor(2) as pool:
            statuses = list(pool.map(update, stubs))
        assert statuses == [0, 0]
        print("Topology accepted")
        name = "CDCRows"
        upstream.create_collection(
            name, dimension=4, consistency_level="Strong", num_shards=1, timeout=30
        )
        mutation = upstream._get_connection().insert_rows(
            name,
            [dict(id=19, vector=[0.0, 1.0, 2.0, 3.0])],
            timeout=20,
            context=upstream._generate_call_context(),
        )
        assert mutation.insert_count == 1
        end = mutation.timestamp
        upstream.flush(name, timeout=25)
        print("Source flushed")

        def transfer(channel):
            mid = (
                dict(WAL_name=4, id=base64.b64encode(b"\x08\x00").decode())
                if mode == "local"
                else dict(WAL_name=1, id="0")
            )
            request = m.DumpMessagesRequest(
                pchannel=channel,
                start_message_id=mid,
                include_start_message=True,
                end_timetick=end,
            )
            rows = [
                result.message for result in stubs[0].DumpMessages(request, timeout=24)
            ]
            events = [x for x in rows if x.properties["_t"] in {"2", "5", "14", "34"}]
            print("source", channel, [x.properties["_t"] for x in rows])
            if not events:
                return None

            def send():
                for event in events:
                    yield m.ReplicateRequest(
                        replicate_message=dict(
                            source_cluster_id="localsrc", message=event
                        )
                    )

            confirmations = [
                res.replicate_confirmed_message_info.confirmed_time_tick
                for res in stubs[1].CreateReplicateStream(
                    send(), timeout=25, metadata=(("cluster-id", "localsrc"),)
                )
            ]
            expected = [int(e.properties["_tt"], 36) for e in events]
            print(
                "confirmed",
                channel,
                len(events),
                len(confirmations),
                expected == confirmations,
            )
            target = channel.replace("localsrc-", "localdst-")
            state = stubs[1].GetReplicateInfo(
                m.GetReplicateInfoRequest(
                    source_cluster_id="localsrc", target_pchannel=target
                ),
                timeout=5,
            )
            checkpoint = state.HasField(
                "checkpoint"
            ) and state.checkpoint.time_tick >= max(expected)
            print("checkpoint", target, checkpoint)
            return dict(
                channel=channel,
                target=target,
                events=[int(e.properties["_t"]) for e in events],
                sent_ticks=expected,
                confirmed_ticks=confirmations,
                checkpoint_at_or_after_last=checkpoint,
            )

        with ThreadPoolExecutor(16) as pool:
            counts = list(pool.map(transfer, config["clusters"][0]["pchannels"]))
        active = [r for r in counts if r]
        save(folder / (mode + "-ticks.json"), active)
        types = sorted(t for group in active for t in group["events"])
        sent = sum(len(group["sent_ticks"]) for group in active)
        confirmed = sum(len(group["confirmed_ticks"]) for group in active)
        matched = all(
            group["sent_ticks"] == group["confirmed_ticks"] for group in active
        )
        checkpoint = all(group["checkpoint_at_or_after_last"] for group in active)
        assert types == [2, 5, 5, 14, 34] and end in [
            tick for group in active for tick in group["sent_ticks"]
        ]

        for i in range(12):
            if downstream.has_collection(name):
                break
            time.sleep(1)
        else:
            raise AssertionError("Target did not receive DDL")
        print("Target DDL")
        for i in range(12):
            try:
                rows = downstream.query(
                    name, filter="id > 0", output_fields=["id", "vector"], timeout=5
                )
                print("count", len(rows))
                if len(rows) == 1:
                    break
            except Exception as exc:
                print("pending", type(exc).__name__)
            time.sleep(1)
        else:
            raise AssertionError("Target missing rows")
        print("mirrored", rows)
        assert int(rows[0]["id"]) == 19 and list(rows[0]["vector"]) == [
            0.0,
            1.0,
            2.0,
            3.0,
        ]
        row = [int(rows[0]["id"]), list(map(float, rows[0]["vector"]))]
        source_row = upstream.query(
            name,
            filter="id > 0",
            output_fields=["id", "vector"],
            consistency_level="Strong",
        )
        assert (
            len(source_row) == 1
            and [int(source_row[0]["id"]), list(source_row[0]["vector"])] == row
        )
        valid = sent == confirmed == 5 and matched and checkpoint
        return {
            RPC: dict(
                code=0,
                classification="positive" if valid else "incomplete",
                positive=valid,
                met=valid,
                channels=16,
                events=types,
                sent=sent,
                confirmed=confirmed,
                all_clocks_match=matched,
                checkpoint_reached=checkpoint,
                row=row,
            )
        }


if __name__ == "__main__":
    mode = sys.argv[1]
    folder = Path(sys.argv[2])
    if mode == "compare":
        left, right = [
            json.loads((folder / (s + ".json")).read_text())
            for s in ("local", "compose")
        ]
        diff = differences(left, right, {RPC})
        review = dict(
            version="3.0.8",
            engine=os.environ["C2_SHA"],
            image=os.environ["C2_COMPOSE"],
            expected=1,
            matched=int(not diff),
            cases={RPC: dict(scope=SCOPE, local=left[RPC], compose=right[RPC])},
            positive=[] if diff else [RPC],
            diff=diff,
        )
        save(folder / "summary.json", review)
        save(folder / "diff.json", diff)
        print("stream", review["matched"], "/ 1", left)
        sys.exit(int(bool(diff)))
    assert mode in ("local", "compose") and __debug__
    save(folder / (mode + ".json"), run(mode, folder))
