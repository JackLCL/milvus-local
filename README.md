# Milvus Local

## Install and start

**Linux x86-64** (`x86_64`, 89.79 MB)

```bash
curl -fsSL https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2/install.sh | bash
```

**Linux ARM64** (`aarch64`, 88.91 MB)

```bash
curl -fsSL https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2/install-arm64.sh | bash
```

Choose the command that matches `uname -m`. The installer verifies the download, installs `~/.local/bin/milvus` and starts the service. When `Ready` is `true`, connect to `http://127.0.0.1:19530`.

Milvus Local runs a persistent vector database in one process. Apps and agents can share it without Docker or separate etcd and object storage services.

The [v3.0.8-local.2 developer preview](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.2) requires Linux with 4 KiB pages, Bash, curl and a home directory that allows executables. If you already have another version installed, back up your data and try the preview under a fresh account.

[Platform requirements](release/README.md) · [Verify signatures](release/signing/README.md) · [Build from source](BUILD.md) · [Watch the demo](docs/milvus-local-quickstart.mp4)

<p align="center">
  <img src="docs/milvus-local-demo.gif" width="800" alt="Install and start Milvus Local with curl, check readiness, insert and search three memories with PyMilvus, then run milvus stop.">
</p>

## Run a search

Use your Milvus SDK for vector search, BM25 full-text search, hybrid search and metadata filters. The [example](examples/search.py) includes three vectors and needs no model or API key. Run it in a Python virtual environment.

```bash
python -m pip install pymilvus==3.0.7
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/examples/search.py | python
```

```text
Inserted: 3
Top match: Write reports in English
```

The filter `user == "sam"` retrieves Sam’s preference for reports in English. The example removes only its temporary collection when it finishes.

## Manage the service

```bash
milvus status   # Check readiness
milvus stop     # Stop and keep your data
milvus          # Start again
```

Agents can read `ready` and `uri` from `milvus status --json`. Data stays in `~/.milvus/data`. If your shell cannot find `milvus`, use `~/.local/bin/milvus` instead, for example `~/.local/bin/milvus stop`.

## Runtime footprint

The default source build produces a **162.55 MB** self-extracting package. We verified startup with 1 CPU, 512 MiB RAM and a 2 GiB workspace. [See startup time, memory and read/write measurements](docs/measurements.md).

To build on Linux x86-64, prepare the [build environment](BUILD.md#prerequisites) and run `make install` or use the [source installer](install.sh).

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

Report problems in [GitHub Issues](https://github.com/JackLCL/milvus-local/issues) or read the [contribution guide](CONTRIBUTING.md).
