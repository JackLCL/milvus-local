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

The default build uses the native libraries from the Milvus 3.0.8 CPU image. Its self-extracting package measured **162.55 MB** and the installed executable measured 958 MB. Allow extra space for both files, your data and backups. The source build also needs temporary storage for the toolchain and native inputs.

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

We compared reads, writes and searches with Python, Node.js, Java and Go. With the source offline, we restored snapshot and binlog backups into separate fresh Compose instances and verified primary keys, vectors, scalar fields, updates and deletes. Follow the [migration guide](migration/MILVUS_BACKUP.md) to configure the target service and object storage. Verify your data before switching the SDK endpoint.

[Milvus Backup](https://github.com/zilliztech/milvus-backup) and [Lingua resources](native/lingua/README.md) download on first use. See the [installer guide](installer/README.md) and [native engine overview](engine/README.md).

This checkout is for local development. The generated packages are for private evaluation pending distribution review. See [build inputs and notices](BUILD.md#distribution).
