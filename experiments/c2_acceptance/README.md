# Compare Milvus Local with Standalone 3.0.8

This Linux x86-64 acceptance suite compares a local build of Milvus Local v3.0.8-local.3 with Milvus Standalone 3.0.8 running under Docker Compose. Each test creates disposable instances. Local uses Woodpecker for its write-ahead log and the Compose fixture uses the default RocksMQ. Compare behavior, recovery and [migration with the official Milvus Backup CLI](../../docs/milvus-backup.md) through the public interfaces. The two services have different on-disk layouts.

The SDK and CLI `version` fields report Milvus core version `3.0.8`. The CLI's `local_version` reports `3.0.8-local.3`. The directory name and `C2_*` variables retain an earlier internal name for the Local build under test.

## Prepare the test host

These dependencies are for contributors running the comparison. To run the prebuilt database, see the [quickstart](../../README.md#install-and-start).

1. Follow the [build instructions](../../BUILD.md). Keep `out/milvus`, `out/milvus.run`, `out/milvus-local-v3.0.8-local.3-linux-amd64.run`, `out/manifest.json`, `out/release.json` and `.cache/engine-v2/core` together. The core tree can come from the pinned archive without Git history. Keep the build unchanged for the entire test.
2. Use a Linux host with user, network and PID namespaces, `ip`, `slirp4netns`, a local Docker daemon with Compose v2, uv, Python 3.11, Go, Java, Maven, Node.js and npm. The suite expects the local Docker socket at `/var/run/docker.sock`.
3. Run the following commands from the repository root. Setup prepares `.cache/testsdk`, a test-only copy of the official Milvus Backup 0.6.4 binary, pinned images and the test model at `out/compact-v2/lingua-3.0.8-amd64.bin`. Two cold-start cases require HTTPS access to `static.crates.io`. The runner downloads the Milvus 3.0.8 Go protocol module if it is missing.

```bash
bash tests/setup.sh
out=".cache/accept/core-$(date +%s)"
bash experiments/c2_acceptance/run.sh --core "$out"
```

Each run requires a new output directory. The runner creates private Local instances, Compose projects, loopback ports and test credentials. It accepts no existing database endpoint.

## Choose a profile

- **Core** (default) covers installation and failure handling, single-process operation, repeated starts and stops, [SDK interoperability](sdk/README.md), [administration](admin/README.md), RPC and HTTP endpoints, [data and search](features/README.md), [authentication](auth/README.md), replication, interrupted recovery, crashes after acknowledged writes and backup migration in both formats. The additional [RPC checks](rpcmore/README.md) and [external collection tests](rpcexternal/README.md) distinguish successful operations from matching error responses.
- **Full** adds three sequential tests for a one-CPU, 512 MiB budget, acknowledged writes under disk pressure and recovery after running out of space. Each test creates a fresh 1 GiB ext4 loopback filesystem. Use an isolated host with cgroup v1, two available logical CPUs, `mkfs.ext4` and noninteractive sudo access for the loopback mount, permissions and cleanup. Replace `--core` with `--full` and choose a new output directory. The core profile lists omitted checks in `not_run`.

Set `MILVUS_LOCAL_MAX_DOWNLOAD_BYTES` to a positive integer to require a package strictly smaller than that byte count. Leaving it unset records the size without enforcing a limit. Use the same budget when reviewing results offline.

## Read the evidence

- `identity.json` records the profile, executable and package digests, sizes and source checks. The suite compares 13 source files with upstream SHA-256 values and allows the repository's specific HTTP v2 handler patch. It also extracts the server from the pinned container image to check 149 RPC descriptors. These checks cover selected inputs only.
- `cases.csv` lists individual cases. `rpc.csv` relates endpoint responses to successful scenarios on both sides. Shared errors, unimplemented methods and operations requiring additional nodes are distinct outcomes. Matching response codes alone cannot establish feature support.
- The installation, fault and migration directories contain the detailed records. For migration, the suite takes data from a live Local instance, stops the source and its object store, then restores snapshot and binlog archives into separate fresh Compose targets. Checks include fields, partitions, indexes, float vectors, deletions, updates, automatic IDs and exclusion of writes after the backup cutoff.
- Inspect `gates`, `counts` and `errors` in `acceptance.json`. Exit code 0 means all selected local checks passed. Code 1 indicates at least one `FAIL` or `BLOCKED` result, including unresolved admin probes or missing positive RPC evidence. Code 2 indicates missing or inconsistent evidence during evaluation. Preflight or setup failures can also stop a run before it produces a report.
- `external-status.json` reports upgrade and rollback, Kubernetes Operator, managed cloud, physical power loss and public installation separately. Missing external records produce `BLOCKED` without changing the local result. The suite only reads [imported evidence](external.md) for these checks.

## Review a run offline

Use a trusted copy of the output directory, including `identity.json`, `stages.txt` and all group JSON and JSONL files. Avoid sharing private logs, credentials or failed workspaces. Set `out` to that copy. The Python standard library is sufficient for the following commands.

```bash
bash experiments/c2_acceptance/run.sh --report "$out"
C2_EVIDENCE="$out" python3 -BS experiments/c2_acceptance/test_report.py
python3 -BS experiments/c2_acceptance/test_external.py
```

The report command rewrites the local and external summaries and both CSV files. Negative tests modify temporary copies. The core profile skips two checks that require the full profile's one-CPU evidence. The external validator tests use synthetic records.
