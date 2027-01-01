# Compare administrative operations with Standalone

Run the following commands from the repository root after [preparing the acceptance environment](../README.md#prepare-the-test-host). The first starts disposable instances of Milvus Local and Milvus Standalone 3.0.8. The second replays recorded responses to test the comparator.

```bash
bash experiments/c2_acceptance/admin/run.sh
.cache/testsdk/venv/bin/python -B experiments/c2_acceptance/admin/test_compare.py
```

The default output directory is `.cache/accept/admin`. To change it, pass the new path as the first argument to `run.sh` and set `ADMIN_OUTPUT` to the same path for replay. The suite compares behavior. Recorded timings include fixture activity and cannot establish performance rankings.

## Test setup

The suite requires PyMilvus 3.0.7, the MinIO Python client, Linux `unshare`, Docker Compose, locally cached images and `out/milvus` with its build manifest. It verifies the artifacts and versions and accepts no external connection address. Local runs in separate user, network and PID namespaces with a temporary `HOME`. [targets.py](../../../tests/sdk/targets.py) creates a fresh Compose project and checks for the default RocksMQ. Backup and import operations use dedicated test buckets.

## Review a run

Each `run-*` directory contains raw results, JSONL records, private diagnostics and a comparison. The parent `summary.json` and `cases.csv` reflect the most recent **completed comparison**. Check that the summary's `run` matches the path printed for this run.

1. Check each side's `version`, `identifier` and `sdk`. Require `coverage_ok` and check `counts` for `test_error`, `difference` or `both_unexpected`.
2. Compare `local_wire`, `compose_wire` and the selected response fields. The full method and status sequences are in `local.json` and `compose.json`. Polling and retry counts can differ. The comparator checks RPC and code sets and selected application values. A case with no recorded RPC is a test error.
3. Inspect `equal_probe_error` for each method. Some probes deliberately omit parameters or use missing resources. Matching errors say little about valid input. Only probes can receive `equal_unimplemented` for a shared gRPC `UNIMPLEMENTED` response. If both sides fail an operation expected to work, the comparison fails.

`equal_success` means both operations succeeded with matching selected values. `equal_rejection` means both returned the expected error. The exit code is 0 for matching behavior and required coverage, 1 for environment or collection failures and 2 for differences, test errors, shared unexpected results or lost coverage. Replay tests inject missing cases, changed rows or codes, client-side rejection without an RPC and a shared failure.

## Scope

- Cases cover databases, schema changes, partitions, aliases, indexes, reads and writes, resource groups, users and roles, snapshots, compaction, diagnostics and file resources. Authentication is off by default. Role grants and metadata reads cannot establish cross-user isolation. See the [authorization checks](../auth/README.md).
- The TTL case reads a record before checking its four-second expiry. An S3 bulk import checks job completion, row count and all ten deterministic primary keys. After the job succeeds the test allows up to 35 seconds for visibility. See `bulk.visibility` in the private logs for the initial query and retries.
- This suite only probes responses for external snapshot export and restore, external table refresh, invalid jobs and unavailable interfaces. It records disabled or unimplemented row-level security, Storage V3 and administrative services separately. A local snapshot restore cannot establish migration across environments or versions. Multi-node scheduling, replication, cloud transfer, failure recovery and full permission boundaries require dedicated tests.
