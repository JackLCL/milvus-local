# Back up, restore and migrate Milvus Local

Use `milvus backup` to save a portable archive, `milvus restore` to open a copy in Local, or `milvus migrate` to restore into another deployment. All three commands run without Python or Docker on the Local host. They call [Milvus Backup v0.6.4](https://github.com/zilliztech/milvus-backup/releases/tag/v0.6.4) when needed.

For Milvus Local v3.0.8-local.2, the CLI selects the Linux x86-64 or ARM64 backup tool. The [same-version acceptance suite](../experiments/c2_acceptance/README.md) tests Linux x86-64 with Milvus 3.0.8 Standalone under Docker Compose. It closes the source and its object store, then restores snapshot and binlog archives to separate fresh targets. Check each target environment independently. Cloud recovery remains unverified.

## Back up and check a local copy

The local backup and restore examples assume the default Local configuration with Milvus authentication off. The `TARGET_MILVUS_USER` and `TARGET_MILVUS_PASSWORD` variables apply only to an external migration target.

Start Local with a collection you want to keep. Pause writes and schema changes, especially for backups spanning several collections. Use a new directory outside `MILVUS_LOCAL_HOME` (default `~/.milvus`) with an existing parent. The commands below assume `~/.local/bin` is on your `PATH`. You can also run `~/.local/bin/milvus` directly.

```bash
milvus backup ./saved
milvus restore ./saved --suffix _copy
```

Load the copied collection and compare its records and search results with the original. A suffix avoids name collisions on the same instance. To move the archive to an empty Local instance, copy the entire directory including `receipt.json`, start Local there and run `milvus restore ./saved`. The original service can be offline.

The default directory for `milvus backup` is `./backup`. An existing directory is never overwritten. This example backs up only the `notes` collection in the default database. Replace `default.notes` with your database and collection name.

```bash
milvus backup ./logs-export --format binlog --filter default.notes --json
```

| Format | What the CLI saves | Restore strategies |
| --- | --- | --- |
| `snapshot` (default) | Local stages the archive in its built-in object store under `backup/<name>/` and copies it to disk. | `restore_snap` preserves snapshot indexes. Use `--strategy import_snap` for row import and index rebuilding. |
| `binlog` | Milvus Backup writes directly to disk. The CLI runs `l0compact` and keeps the original and a `_folded` copy. Allow space for both. | `merged_seg` is the default. `--strategy per_seg` restores individual segments. Use the folded copy because Milvus 3.0.8 can reject direct imports containing L0 deletions. |

With `--json`, check the exit code and then read the single output record. A successful operation reports `status` as `backed_up`, `restored` or `migrated` for a self-managed target. The record includes `backup`, `format`, `collections` and `name`. The last field names the archive subdirectory you can pass to Milvus Backup. The service's `ready` flag describes server readiness only.

### Tool download and archive safety

- Installing and starting Local skips the backup tool. On first use, the CLI verifies the downloaded archive and extracted executable with SHA-256. Subsequent runs recheck the cached executable at `~/.milvus/tools/milvus-backup/0.6.4/milvus-backup` by default. Operations start a temporary process and hold the instance lock, so other lifecycle commands may wait.
- Set `MILVUS_BACKUP_URL` to the complete, matching official archive URL for an internal mirror. HTTPS, loopback HTTP and absolute local file URLs work. An x86-64 example is `file:///mnt/mirror/milvus-backup_0.6.4_Linux_x86_64.tar.gz`. Verification failures stop the operation.
- Keep backups on independent storage. Protect the original snapshot, staged objects and local archives. The CLI checks file hashes against the receipt before restore. Only restore trusted archives. An interrupted export can leave a partial directory without a valid receipt. Inspect it and use a new directory for the next attempt.
- Copying a live `~/.milvus/data` directory does not produce a Milvus Backup archive. The [single-collection snapshot script](README.md) also uses a separate manifest format.

## Migrate to Standalone or a Kubernetes Operator cluster

This is a one-time transfer. Write activity after the backup cutoff stays on the source. Use a target Milvus endpoint and the S3-compatible storage that the target actually uses. The CLI needs access to both endpoints. Snapshot restore also lists collections through the target's Milvus REST API. Confirm that the target can read its bucket.

For Docker Compose, use the published host ports. For Kubernetes, set `NAMESPACE` and `INSTANCE`, adjust the Service names for your deployment and run one forward in each of two terminals. Keep both running until you verify the restored data.

```bash
kubectl -n "$NAMESPACE" port-forward svc/"$INSTANCE"-milvus 29530:19530 --address=127.0.0.1
kubectl -n "$NAMESPACE" port-forward svc/"$INSTANCE"-minio 29000:9000 --address=127.0.0.1
```

Supply the destination's `TARGET_S3_ACCESS_KEY` and `TARGET_S3_SECRET_KEY` through the environment or a secret manager. Do not reuse Local's object store credentials. If Milvus authentication is enabled, set both `TARGET_MILVUS_USER` and `TARGET_MILVUS_PASSWORD`. The default `TARGET_S3_REGION` is `us-east-1`.

Replace the example addresses, bucket and storage root with your target's values. The CLI accepts HTTPS or loopback HTTP. The tests used the MinIO protocol with static keys.

```bash
milvus migrate ./saved \
  --uri http://127.0.0.1:29530 \
  --storage http://127.0.0.1:29000 \
  --bucket local-target --root files --json
```

- An existing archive lets you stop the source before migration. Omitting `./saved` tells the CLI to create and keep a new `backup-<random>` directory in the current directory before restoring. This mode requires a running source and accepts `--format` and `--filter`. Use `--suffix _copy` to avoid collection name conflicts.
- For snapshots, the CLI stages each object in a separate random prefix in the target bucket and verifies it by reading it back. Each object must fit in one PUT of at most 5 GiB. The JSON field `target_prefix` identifies the staging prefix. Wait until the restore job has finished, the target data is independently usable and another backup exists before cleaning up according to your retention policy. Preserve the active Milvus storage root.
- On a fresh 3.0.8 target, collection listing may work before StreamingNode owns its channels. For `restore_snap` on an empty target the CLI allows 15 seconds from the first successful list, including upload time, then checks the API again. Slower hosts can take longer. The CLI never automatically resubmits a restore. On timeout, check jobs, collections and indexes before retrying from the retained archive.
- Load the restored collections. Compare schemas, primary keys, row counts, updates, deletions, vectors, indexes, filters and representative searches before changing the application's SDK endpoint and credentials.

## Submit a Zilliz Cloud migration

Set `ZILLIZ_CLOUD_API_KEY` and `CLUSTER_ID` through your environment. The following command uploads the data and submits a job. Only run it for a destination authorized to receive the archive.

```bash
milvus migrate ./saved --cloud "$CLUSTER_ID" --json
```

A response with `status=submitted` and a `job_id` confirms submission. Check the final job status, indexes, row counts and search results in the destination. This preview has verified that the backup tool can read the local archives. No live cloud upload or recovery was tested. Test both formats with synthetic data for the target version, cluster and region before relying on them.

For direct use of `milvus-backup migrate`, see the [Cloud migration guide](https://docs.zilliz.com/docs/via-stage). Run `get` first to inspect the local archive. In the v0.6.4 v2 configuration, set `backup.storage.provider` to `local` and `rootPath` to the archive's parent directory. Use `zillizCloud.endpoint` for the API endpoint and keep the key outside the repository. The [v0.6.4 upload code](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/internal/migrate/volume.go#L161-L170) handles AWS and GCP staging volume responses.

## Advanced workflows with Milvus Backup

The [archive format](https://milvus.io/docs/milvus_backup_overview.md) and [object transfer mode](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/docs/user_guide/transfer.md) are separate settings. Both archive formats copy data. Milvus Backup v0.6.4 requires supported object storage for snapshot creation. A disk-only destination works for binlogs.

With both stores on the same S3 service, `transfer.mode: direct` uses a server-side copy. A local disk failure can still affect both copies. For a separate target MinIO service, `streaming` requires network access from the backup process to both stores. The Local CLI uses `auto`.

### Optional Python export helper

Use the built-in CLI for routine backups on either architecture. The [Python helper](official_backup.py) uses a separate tool download pinned to Linux x86-64. To locate the CLI it checks `$MILVUS_LOCAL_HOME/current/milvus` first, then `~/.local/bin/milvus` for portable installations. Set `MILVUS_LOCAL_BIN_DIR` to the absolute directory containing your CLI if the portable executable lives elsewhere.

For a compatible running instance, use the repository root, the same OS account and the correct `MILVUS_LOCAL_HOME`. Pause application writes, schema changes and lifecycle operations. Prepare the pinned tool and Python 3.11 test environment once.

```bash
bash tests/backup/prepare.sh
bash tests/sdk/prepare.sh python
```

Choose a new private directory with an existing parent. Select one of the commands below. The default is a snapshot of all collections, without RBAC. Add `--filter default.notes` for a single collection named `notes`.

```bash
.cache/testsdk/venv/bin/python migration/official_backup.py "$HOME/local-snapshot"
```

```bash
.cache/testsdk/venv/bin/python migration/official_backup.py "$HOME/local-binlog" --format binlog
```

The helper reads the running instance's ports and credentials, generates a temporary v2 configuration and invokes the official tool. The embedded source uses MinIO with bucket `milvus-local`, root `files` and an instance-specific port. Avoid hardcoding port 9000 or setting the source storage provider to `local`.

For snapshots the helper reads each staged object twice to verify its SHA-256. For binlogs it preserves the original archive and generates a folded copy. A direct import of an original archive containing L0 deletions returned code 2100 in testing. The helper checks the preferred archive on disk with `milvus-backup get` and prints one JSON record on success. The `name` field selects that archive, `original` identifies the first copy and `receipt.json` records the file digests.

### Restore manually with a v2 configuration

1. Start with an empty target and a [v2 configuration](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/configs/backup.yaml) pointing `milvus.grpc` and `milvus.storage` at the target and its actual storage. Check collection creation and writes first. Set `restore.concurrency.collections: 1` for serial restore. In one test, parallel snapshot restore after a list-only check timed out during collection creation with code 10001. A fresh target with binlog restore first and serial restore succeeded. The cause of the timeout remains unconfirmed.
2. For a snapshot, copy the entire `<name>/` tree, including `meta/` and `bundle/`, to `backup/<name>/` in the destination bucket. Preserve relative paths and compare checksums. Configure `backup.storage` with the same service and bucket as `milvus.storage` and set the backup root to `backup`. Testing moved data from `milvus-local` through disk to a different bucket, `a-bucket`.
3. For binlogs, set `backup.storage.provider` to `local` and `backup.storage.rootPath` to the absolute parent directory of `<name>/`. For a raw archive containing L0 deletes, run `milvus-backup l0compact -n "$ORIGINAL" -o "$FOLDED"` with the same backup configuration. Both the Local CLI and Python helper already do this.
4. Confirm that the target collection names are available. Set `NAME` to the preferred archive name and `CFG` to the target configuration file. Choose **one** restore strategy.

```bash
TOOL=.cache/backup-tool/milvus-backup
```

To restore a snapshot from the target's own bucket and reuse its indexes, run the following command.

```bash
"$TOOL" --config "$CFG" restore -n "$NAME" --strategy restore_snap
```

To import snapshot rows and rebuild indexes on Milvus 3.0.8, use the following command.

```bash
"$TOOL" --config "$CFG" restore -n "$NAME" --strategy import_snap --snapshot_source own_bucket --rebuild_index
```

For a folded binlog archive, use the following command.

```bash
"$TOOL" --config "$CFG" restore -n "$NAME" --strategy merged_seg --rebuild_index
```

Follow the same data validation and timeout checks as for the built-in CLI. See the [restore strategies](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/docs/user_guide/mul_seg_restore.md) for the differences between snapshot recovery and index rebuilding.
