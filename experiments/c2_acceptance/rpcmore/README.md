# Additional RPC and replication checks for Milvus 3.0.8

The [main comparison](../README.md) tracks whether an RPC was called and whether the test observed a successful operation. This suite examines cases where a response alone leaves the outcome unclear.

After [preparing the test host](../README.md#prepare-the-test-host), run both checks from the repository root. Each creates fresh Milvus Local and Docker Compose instances. Neither connects to an existing database.

```bash
checks=experiments/c2_acceptance/rpcmore
out=$(mktemp -d)
bash "$checks/run.sh" "$out/rpcmore"
bash "$checks/stream.sh" "$out/stream"
```

[env.sh](../env.sh) verifies the Local build and Compose image. Local runs in isolated namespaces with a temporary home. Compose uses a random project name, loopback ports and the default RocksMQ. Cleanup removes the project and volumes. The first command also requires a cached `python:3.8.20-slim-bookworm` image. It supplies a deterministic Text Embeddings Inference (TEI) endpoint that shares the test container's network namespace and listens only on loopback.

## Single-node checks

`$out/rpcmore/summary.json` records responses, assertions and source evidence for 19 RPCs. The source check compares the extracted engine files with upstream digests for [core.lock](../../../core.lock), then records paths, line numbers and digests. A side's `met` field indicates that the scenario matched its expectation. The `positive` field requires evidence of a successful operation. Missing results, differences or unmet expectations cause a nonzero exit.

| Outcome under test | What to look for |
| --- | --- |
| Successful operations | Change the TextEmbedding batch size from 8 to 4 and read back the configuration and both vectors. Move the only QueryNode to a new resource group and verify the node counts in both groups. Transfer a loaded replica, verify placement and read the original row. |
| Fixed upstream rejections | Check the code and reason for two legacy function operations, eight row-policy or principal-tag methods, two legacy indexed-segment methods, `CalcDistance` and `ReplicateMessage`. These expectations apply only to this pinned build. |
| Insufficient nodes | An empty `LoadBalance` request succeeds. For a real sealed segment, Milvus removes the source node from the candidates in its replica. With no other QueryNode, the test checks the rejection reason and verifies the original data. |
| Single-primary protection | With no peer, `CreateReplicateStream` must ignore a replayed local WAL message. Verify acknowledgement count, row count and duplicate records in native logs. The two-instance test separately checks successful replication. |

## Two-instance replication

The suite tests Local to Local and Compose to Compose, each with independent source and destination instances. It applies `UpdateReplicateConfiguration` to both sides in parallel, configuring 16 physical channels per side and a single source-to-destination link.

The client bounds `DumpMessages` by the actual source write timestamp. For the single-shard collection it forwards five messages covering collection creation, indexing, load configuration and insert to `CreateReplicateStream`. It preserves payloads, properties and order within each channel. Both peers already have the topology, so those events are skipped.

Check the acknowledgement timestamps in `$out/stream/local-ticks.json` and `$out/stream/compose-ticks.json`. The test compares each confirmation with its source timestamp, checks that `GetReplicateInfo` advanced the checkpoint to at least the end of the batch and compares primary keys and full vectors on both sides.

The result covers a finite portion of the log. Continuous synchronization requires a separate CDC role, described by `GetMilvusRoles` in upstream `cmd/milvus/util.go`. Cross-engine replication, continuous recovery and failover are outside this test.
