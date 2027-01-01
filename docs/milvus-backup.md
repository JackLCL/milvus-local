# Use Milvus Backup with Milvus Local

Use the official [Milvus Backup CLI](https://milvus.io/docs/milvus_backup_0_6_cli.md) for collection backups, restores and transfers. It runs separately from `milvus`. The .3 development build leaves these operations to the official tool. The signed .2 preview still has its original CLI. The examples below work with both builds.

## Connect to the running instance

1. Install the Linux binary for your architecture from [Milvus Backup v0.6.4](https://github.com/zilliztech/milvus-backup/releases/tag/v0.6.4). Verify the archive against the release checksums and put `milvus-backup` on your `PATH`. This example uses Bash and `jq` to prepare the configuration. These are separate from the database.
2. Start Local with `milvus`. Run the tool on the same host under the same account with the same `MILVUS_LOCAL_HOME`. Use a shell where both commands are on `PATH`. Pause writes and schema changes for a consistent comparison.
3. Run the following block in that shell. It creates a private working directory and writes a [v2 configuration](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/configs/backup.yaml) in JSON syntax, which YAML accepts. Stop if any command fails.

```bash
umask 077
root="${MILVUS_LOCAL_HOME:-$HOME/.milvus}"
work=$(mktemp -d) && cd "$work" &&
milvus status --json | jq -e \
  --slurpfile instance "$root/data/instance.json" \
  --slurpfile process "$root/run/process.json" '
  $instance[0] as $i | $process[0] as $p |
  if .ready != true or .pid != $p.pid or $i.port != $p.port then
    error("Check the running Local instance")
  else
    {provider: "minio", address: "127.0.0.1", port: $i.s3_port,
     bucketName: "milvus-local", rootPath: "files", region: "us-east-1",
     useSSL: false, auth: {type: "static", accessKeyID: $i.access_key,
                          secretAccessKey: $i.secret_key}} as $store |
    {configVersion: "v2",
     milvus: {grpc: {address: "127.0.0.1", port: $p.port},
              management: {endpoint: "http://127.0.0.1:\($p.metrics_port)"},
              storage: $store},
     backup: {storage: ($store + {rootPath: "backup"}), pauseGC: true},
     restore: {concurrency: {collections: 1}},
     log: {level: "warn", file: {path: ""}}}
  end' > backup.yaml
```

Keep `backup.yaml` and logs private. The file contains object storage credentials. The example assumes default Milvus authentication settings. If you enabled authorization, set `milvus.user` and `milvus.password` in the private file before running the tool.

Local uses a loopback S3 service with the MinIO protocol, bucket `milvus-local` and data prefix `files`. The SDK port alone is insufficient. The tool also needs the instance's storage port and credentials, plus the running process's management endpoint to pause garbage collection. Regenerate the file after a restart or when switching instances. The management port can change. Leave Local's metadata files untouched.

## Restore a copy in the same instance

Choose an existing collection in the default database. Replace `notes` below with its name. Use a new backup name and an unused suffix. Run these commands in the private directory from the previous step.

```bash
milvus-backup create -n notes_demo --format snapshot --filter notes --config backup.yaml
milvus-backup get -n notes_demo --config backup.yaml
milvus-backup restore -n notes_demo --suffix _copy --config backup.yaml
```

Check that `get` lists the expected collection. Load `notes_copy` and compare its schema, indexes, row count, primary keys and search results with `notes`. Keep Local running throughout the operation.

**This example stores the snapshot on the same disk as the database.** A disk failure can destroy both copies. For independent recovery, copy the complete `backup/notes_demo/` object prefix to separate storage and verify the copy, or configure a separate [backup destination](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/docs/user_guide/transfer.md) reachable by the tool and Milvus. Never copy a running instance's data directory as a substitute for a backup.

## Move to another instance

Create the backup on the source. For the restore, use a separate configuration with the **target** Milvus endpoint, credentials and object storage. For another Local instance, repeat the connection step there. For Standalone or a cluster, use its actual deployment settings. Keep the source intact until the target passes verification.

- **Snapshot** — For `restore_snap`, use an S3 client to copy the complete named snapshot folder into an unused `backup/<name>/` prefix in the target bucket. Preserve every relative path under `meta/` and `bundle/`. Verify the uploaded files. Point `backup.storage` at that bucket with `rootPath: backup`. Keep `milvus.storage` on the target data prefix.
- **Binlog** — For a disk archive, set `backup.storage.provider` to `local` and `backup.storage.rootPath` to the absolute directory **containing** the named archive. Keep `milvus.storage` on its actual object store. For a raw binlog with L0 deletions, use the official `milvus-backup l0compact` command before restoring to Milvus 3.0.8.

Replace `NAME` and `target.yaml` with the archive name and the target configuration. Use an empty target or add `--suffix _copy` to avoid name collisions. Check the archive before choosing one of the two restore commands.

```bash
milvus-backup get -n NAME --config target.yaml
```

For a snapshot, use the snapshot restore strategy.

```bash
milvus-backup restore -n NAME --strategy restore_snap --config target.yaml
```

For a binlog archive, import the segments and rebuild the indexes.

```bash
milvus-backup restore -n NAME --strategy merged_seg --rebuild_index --config target.yaml
```

Verify the restored collections before switching clients. Check [restore strategies](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/docs/user_guide/mul_seg_restore.md) and [version compatibility](https://github.com/zilliztech/milvus-backup/blob/v0.6.4/README.md) before transferring between versions. For Zilliz Cloud, follow the [provider's migration guide](https://docs.zilliz.com/docs/via-stage).

## Use an archive from the .2 preview

Keep the entire exported directory, including `receipt.json`. The receipt records checksums and the name of the official archive. For a trusted export, run these commands from its top-level directory.

```bash
jq -r '.sha256 | to_entries[] | "\(.value)  \(.key)"' receipt.json | sha256sum --check --strict
jq '{format, name, collections}' receipt.json
```

Stop on any error, missing file or checksum mismatch. Use the receipt's `name` as `NAME` in the matching procedure above. For binlogs, this normally selects the `_folded` copy. For snapshots, upload the directory named by `name` to the target object store. The official CLI reads the archive itself. It does not process the Local receipt.

After verification, remove the private configuration and any logs you no longer need. Retain the backup and its checksums on independent storage.
