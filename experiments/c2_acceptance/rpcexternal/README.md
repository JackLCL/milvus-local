# External collection and manifest RPC checks

This comparison uses the pinned SDK environment with PyArrow and the disposable [administration fixtures](../admin/README.md). It accepts no client URI. Each Milvus server reads only the Parquet objects created in its own temporary bucket.

After [preparing the test host](../README.md#prepare-the-test-host), run from the repository root.

```bash
out=$(mktemp -d)
bash experiments/c2_acceptance/rpcexternal/run.sh "$out/rpcexternal"
```

## External collection refresh

Two Parquet files hold 24 rows with a mapped integer column and a four-dimensional vector column. The test waits for the refresh job to finish, finds the completed job in the collection's job list and checks that the returned specifications omit the temporary secret. It builds a vector index, loads the collection and compares every row.

## Manifest updates

In Milvus 3.0.8, DataCoord can return success while skipping an unknown segment, an empty manifest path or a version that has not increased. To verify a real change, the test uses the Storage V3 segment created by the refresh job.

1. Stage a byte-identical manifest at a new, unused key in the temporary bucket.
2. Submit one segment to `BatchUpdateManifest`, then replay the same revision and an older one.
3. Read three native snapshots to verify the path and version before the update, after the update and after the replays. Reload and verify all row values.

The check covers version updates and rollback prevention for one segment. It does not test rewriting column data, cross-store access or concurrent updates.

Review `$out/rpcexternal/summary.json` for the evidence from each side and the `diff` field for unmet expectations. Relevant files in the pinned Milvus 3.0.8 source are `internal/datacoord/ddl/batch_update_manifest.go`, `internal/datacoord/meta/meta.go` and `internal/snapshotio/storage/snapshot_data.go`.
