# Export one collection with a native snapshot

For routine backups and migrations, start with the built-in [Milvus Backup commands](MILVUS_BACKUP.md). They support Linux x86-64 and ARM64 without Python. The optional [snapshot.py](snapshot.py) script here creates a different disk format with its own manifest. Only use it when you need a single collection and control both local deployments.

The script exports a regular collection from the default database of Milvus Local 3.0.8. It restores to a new collection on a Milvus 3.0.8 Standalone or distributed deployment. Both Milvus and MinIO must be reachable on trusted HTTP loopback endpoints. This script has no cloud target.

## Export

Start Milvus Local and pause writes and schema changes. Choose an existing collection in place of `notes` and a new directory in place of `./notes-backup`. Run the commands from the repository root as the user running Local. If you already have the SDK test environment, use `.cache/testsdk/venv/bin/python` and skip virtual environment setup.

```bash
python3.11 -m venv .cache/migration-venv
source .cache/migration-venv/bin/activate
python -m pip install -r tests/sdk/requirements.txt
~/.local/bin/milvus status
python migration/snapshot.py export notes ./notes-backup
```

The script reads the instance configuration from `MILVUS_LOCAL_HOME` (default `~/.milvus`) and checks ownership of the running process using `/proc`. It flushes the collection and creates a point-in-time snapshot. Later writes remain on the source.

Copy the entire export directory. It contains the native objects, original keys, metadata location, a SHA-256 for each file and a checksum for the manifest. The manifest omits credentials. Protect the directory as application data and restore only exports from a trusted source. Checksums detect corruption but cannot establish who supplied the files.

## Restore

Configure the target Milvus instance to use the `milvus-local` bucket in its MinIO service. Expose Milvus and the MinIO S3 API on separate ports on `127.0.0.1`. The example uses `29530` and `29000`. Replace these values with your port mappings. The script expects an unauthenticated local Milvus endpoint, the default database, S3 region `us-east-1` and a MinIO server that supports conditional writes. Each object must fit in one PUT of at most 5 GiB.

Choose a new collection name. In Bash, pass the destination credentials through the environment without displaying them.

```bash
(
  read -rs -p 'MinIO access key ' TARGET_S3_ACCESS_KEY
  echo
  read -rs -p 'MinIO secret key ' TARGET_S3_SECRET_KEY
  echo
  export TARGET_S3_ACCESS_KEY TARGET_S3_SECRET_KEY
  python migration/snapshot.py restore notes_copy ./notes-backup --port 29530 --s3-port 29000
)
```

The script verifies the local files and stops if the destination collection or object prefix exists. It uploads each object under its original key with a conditional write and verifies it by reading it back. The restore job starts only after verification. Load the restored collection with an SDK and compare row counts, primary keys, indexes and representative search results before switching applications.

## Scope and cleanup

- The export covers collection content supported by native snapshots. Accounts, privileges, aliases, other databases and instance-wide settings stay outside the bundle.
- Reserve space for the source snapshot, exported objects, local files and restored data. The snapshot and staged objects on both sides remain after transfer. Record the snapshot name and job IDs printed by the script. Once you have verified the migration and the server has released its references, use the SDK's `drop_snapshot` for this snapshot. Check the manifest and dependencies before removing any objects.
- The script polls each server job for up to 30 minutes. A timeout leaves the job running. Check its state and the destination collection before retrying. The script neither deletes partial uploads nor resumes them. If you must start over, wait for the old job to finish and use a new export directory and unused collection name.
