# Milvus Local

[简体中文](README.zh-CN.md) · [Watch the 55-second demo](docs/milvus-local-quickstart.mp4) · [Build from source](BUILD.md)

**Type `milvus` to run native Milvus on your machine.** Your Python jobs, Node.js apps and agents can share a persistent database at `http://127.0.0.1:19530`. Running the installed service requires no Docker or separate storage setup.

Local runs the Milvus engine, etcd and S3-compatible storage in one process. Use your existing SDK for vector search, BM25 full-text search, hybrid ranking and metadata filters. Move collections to Standalone with Milvus Backup when your team needs a shared deployment.

## Install and start

This is the **v3.0.8-local.2** source preview for Linux x86-64. Check the [build prerequisites](BUILD.md#prerequisites), then run the following commands from the repository root. Docker is used on the build machine to extract the pinned native dependencies.

```bash
make build && (cd out && sha256sum -c SHA256SUMS) && bash out/install.sh --json
export PATH="$HOME/.local/bin:$PATH"
```

```bash
milvus                # Start or reuse the running instance
milvus status --json  # Check ready, uri and pid
milvus version        # Show Local and core versions
milvus stop           # Stop the service and keep the data
```

Run `milvus` again to reopen the same data under `~/.milvus/data`. Agents can call `milvus --json` and connect to the returned `uri` once `ready` is true.

## Runtime footprint

The default build uses the native libraries from the Milvus 3.0.8 CPU image. See the [build prerequisites](BUILD.md#prerequisites) for the compiler host.

| Linux x86-64 | Observed in testing |
|---|---|
| Self-extracting package and installed size | **162.55 MB**, expanding to one 958 MB executable |
| Smallest tested startup environment | **1 CPU, 512 MiB RAM, 2 GiB workspace**, no swap |
| Empty database restart | **1.29 seconds** from running `milvus` to CLI readiness on a 16-thread host |
| Empty database RSS | **127 MiB**, about **76%** less than the three containers on the same host |
| Idle CPU | 2.9% of one CPU |

The small environment completed installation, a REST call, shutdown and restart. Allow extra space for data and backups. We measured memory, CPU and search on the 16-thread host. Local and Compose Standalone both verified all 10,000 vectors of 384 dimensions and achieved 100% Recall@10. One client measured **273.0 and 271.8 vector searches per second**, respectively. Standalone handled batch inserts faster. [See the read and write comparison and method](docs/measurements.md).

## Try agent memory

Start Milvus, then run the [Python example](examples/search.py) from the repository root. Only the example needs PyMilvus. The video uses `jq` to select JSON fields. It includes three small vectors so you can run it without a model or API key.

```bash
python -m pip install pymilvus==3.0.7
python examples/search.py
```

```text
Inserted: 3
Top match: 报告用中文写
```

Lee has the closest vector, but the filter restricts the search to Sam's two memories. The result is Sam's preference for reports in Chinese. The example drops only the temporary collection it created. Here is the search call.

```python
hits = db.search(
    collection_name=name, data=[[1.0, 0.0, 0.0]],
    filter='user == "sam"', limit=1, output_fields=["text"],
    consistency_level="Strong",
)
```

## Choose a deployment

| Your workload | Where to start |
|---|---|
| A local file for a Python script or notebook | [Milvus Lite](https://milvus.io/docs/milvus_lite.md) |
| Multiple apps, agents or integration tests sharing a local SDK endpoint | **Milvus Local** |
| A containerized service with separately managed dependencies and volumes | [Milvus Standalone](https://milvus.io/docs/install_standalone-docker-compose.md) |
| Multi-node scaling or a managed service | [Milvus Distributed](https://milvus.io/docs/overview.md) or [Zilliz Cloud](https://zilliz.com/cloud) |

## Back up, restore and migrate

Once you have a collection to keep, pause writes and choose a new backup directory. Restore with a suffix to inspect a copy locally.

```bash
milvus backup ./saved
milvus restore ./saved --suffix _copy
milvus migrate --help
```

We tested the compact build of this version with Python, Node.js, Java and Go for reads, writes and searches. With the source offline, we restored snapshot and binlog backups into separate fresh Compose instances and verified primary keys, vectors, scalar fields, updates and deletes. Follow the [migration guide](migration/MILVUS_BACKUP.md) to configure the target service and object storage. Verify your data before switching the SDK endpoint.

[Milvus Backup](https://github.com/zilliztech/milvus-backup) and [Lingua resources](native/lingua/README.md) download on first use. See the [installer guide](installer/README.md) and [native engine overview](engine/README.md).

This checkout is for local development. The generated packages are for private evaluation pending distribution review. See [build inputs and notices](BUILD.md#distribution).
