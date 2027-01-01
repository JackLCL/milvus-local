# Verify external test records offline

[external.py](external.py) checks the consistency of evidence collected outside the [local acceptance suite](README.md). The evaluator reads local files only. It never contacts a cluster, cloud service or download site, and it never switches off a host. Reviewers still need to confirm the source of the logs, the target environment and the signature verification procedure.

Place each JSON summary and its nonempty log under `external/` in the results directory. For example, pair `operator_k8s.json` with `operator_k8s.log`. Omit credentials, tokens and user data. Redact logs before computing their digests. Use regular files without symlinks.

- `BLOCKED` means the summary is missing.
- `FAIL` means a check failed, such as a missing log, invalid digest or mismatched result.
- `PASS` means the supplied records satisfy all checks for that scenario.

## Shared fields

Each summary is a JSON object with integer `schema` set to `1`, `engine_sha256` for the tested Local executable, `log_sha256` for the matching log bytes and a `runs` array of objects. The `engine` and `release` fields of `identity.json` identify the executable and package. Digests use 64 lowercase hexadecimal characters. Use positive integers for row counts and PIDs, and JSON booleans for verification flags. See `records` in [test_external.py](test_external.py) for complete synthetic examples.

| File stem | Required runs | What to verify |
| --- | --- | --- |
| `upgrade_rollback` | `before`, `upgraded`, `rollback` in order | Upgrade Milvus 3.0.8 to a newer version built from clean upstream sources and return to the original executable. Check data, SDK calls, searches and reopening at every step. Record the number of manually edited files and minutes spent, including zero. Review these values to assess maintenance work. |
| `operator_k8s` | One `snapshot` and one `binlog` | Use a Kubernetes cluster managed by the Milvus Operator. Record the Operator version, Milvus resource UID, readiness and target server version 3.0.8. |
| `saas` | One `snapshot` and one `binlog` | Use a real Zilliz Cloud cluster. Record its ID, server version and both verified restores. |
| `power_loss` | `after_ack`, `during_index`, `during_compaction` | Cut power at each stage and record distinct boot IDs. Use an independent log to verify counts and digests of acknowledged writes after reopening. Killing a process cannot establish physical power-loss recovery. |
| `public_install` | `fresh` then `repeat` | Use one noninteractive command per run, the same public HTTPS URL, verified signatures, matching binaries and a single service process. Begin with an empty home. Check readiness, JSON status, search, PID and data after reinstall, then stop and verify a restart. |

## Migration checks

Both migration scenarios require Milvus Backup 0.6.4, verified standalone archives, the source database and its object store offline, and a fresh destination for each restore. Give each archive its own digest and each restore a distinct ID. Snapshot restore reuses indexes. Binlog restore rebuilds them.

For each run, include `source` and `destination` records in `checks`. Match `rows` and `dataset_sha256` using the same canonical ordering and encoding for the logical schema, partitions, primary keys, vectors, scalar fields and index definitions. Exclude environment-specific instance IDs. Verify deletes, upserts, automatic IDs, search results and the backup cutoff.

## Test the validator

From `experiments/c2_acceptance`, run `python3 -BS test_external.py -v`. The tests use temporary fixtures for missing evidence, omitted fields, duplicate stages, incorrect data, invalid targets and valid samples. Keep these synthetic records separate from measured results.
