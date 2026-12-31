"""Pinned source markers checked independently of the gRPC outcome."""

import hashlib
import os
import json
from functools import lru_cache
from pathlib import Path

PIN = "5cb562accd9a7228bda1a4310f00171f3aee2547"
RLS = (
    "CreateRowPolicy",
    "UpdateRowPolicy",
    "DropRowPolicy",
    "ListRowPolicies",
    "SetRLSPrincipalTags",
    "GetRLSPrincipalTags",
    "ListRLSPrincipals",
    "DeleteRLSPrincipalTags",
)
FIXED = {
    "AddCollectionFunction": (1100, "AddCollectionFunction RPC is no longer supported"),
    "DropCollectionFunction": (
        1100,
        "DropCollectionFunction RPC is no longer supported",
    ),
    "CalcDistance": (2, "CalcDistance deprecated"),
    "ListIndexedSegment": (2, "unimp"),
    "DescribeSegmentIndexData": (2, "unimp"),
    "ReplicateMessage": (2, "not supported in streaming mode"),
    **{name: (10, "RLS is not supported") for name in RLS},
}
SCOPES = {
    **{name: fragment for name, (_, fragment) in FIXED.items()},
    "AlterCollectionFunction": "TextEmbedding batch size 8 to 4 with readback of configuration and both generated vectors",
    "TransferNode": "Move the only QueryNode to a new resource group and verify both available counts",
    "TransferReplica": "Move a loaded replica into the new group, verify node placement and read the original row",
    "LoadBalance": "Empty operation succeeds. Moving one sealed segment needs a second QueryNode in its replica",
    "CreateReplicateStream": "One primary, no peer. Ignore one real local WAL message, verify no acknowledgement or replay",
}


def evidence():
    root = Path(os.environ["C"])
    assert (Path(os.environ["L"]) / "core.lock").read_text().strip() == PIN
    refs = {}

    @lru_cache(maxsize=None)
    def pinned(path):
        refs = json.loads(
            (Path(__file__).resolve().parents[1] / "contract.json").read_text()
        )["source_files"]
        name = "internal/" + path
        data = (root / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == refs[name], name
        return data.decode()

    def locate(name, path, marker):
        text = pinned(path)
        pos = text.index(marker)
        refs.setdefault(name, []).append(
            dict(
                path="internal/" + path,
                line=1 + text.count("\n", 0, pos),
                sha256=hashlib.sha256(text.encode()).hexdigest(),
            )
        )
        return text[pos:].split("\n}", 1)[0]

    for key, (_, fragment) in FIXED.items():
        body = locate(key, "proxy/impl.go", "func (node *Proxy) " + key + "(")
        assert fragment in body, key
    for key, path, marker in [
        (
            "AlterCollectionFunction",
            "proxy/ddl/function_task.go",
            "func (t *AlterCollectionFunctionTask) PreExecute",
        ),
        (
            "AlterCollectionFunction",
            "util/function/validator/alter_whitelist.go",
            "models.MaxClientBatchSizeParamKey",
        ),
        (
            "TransferNode",
            "querycoordv2/meta/resource_manager.go",
            "func (rm *ResourceManager) CheckIfTransferNode",
        ),
        (
            "TransferReplica",
            "querycoordv2/ddl_callbacks_alter_load_info_transfer_replica.go",
            "func (s *Server) broadcastAlterLoadConfigCollectionV2ForTransferReplica",
        ),
        ("LoadBalance", "querycoordv2/services.go", "dstNodeSet.Remove(srcNode)"),
        (
            "LoadBalance",
            "querycoordv2/handlers.go",
            "no available destination node to balance segments",
        ),
        (
            "CreateReplicateStream",
            "proxy/replicate/replicate_stream_server.go",
            "func (p *ReplicateStreamServer) handleReplicateMessage",
        ),
        (
            "CreateReplicateStream",
            "distributed/streaming/replicate_service.go",
            "primary cluster cannot receive replicate message",
        ),
        (
            "CreateReplicateStream",
            "streamingnode/server/wal/interceptors/replicate/replicates/impl.go",
            "replicate message cannot be received in primary role",
        ),
    ]:
        locate(key, path, marker)
    assert refs.keys() == SCOPES.keys()
    return refs
