# Milvus Local

[简体中文](README.zh-CN.md) · [Local build demo](docs/milvus-local-quickstart.mp4) · [Build from source](BUILD.md)

**Run native Milvus locally.** Apps and agents share a persistent database in one process. Running the service requires no Docker or separate setup for etcd or object storage.

<p align="center">
  <img src="docs/milvus-local-demo.gif" width="800" alt="Install and start Milvus Local with curl, check readiness, insert and search three memories with PyMilvus, then run milvus stop.">
</p>

## Install and start

The [Linux developer preview v3.0.8-local.2](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.2) includes two self-extracting packages. Run the command matching `uname -m`. Use Bash, curl, 4 KiB pages and a home directory that allows executables. Installation needs no compiler or Docker.

**x86-64** (`x86_64`, 89.79 MB)

```bash
curl -fsSL https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2/install.sh | bash
```

**ARM64** (`aarch64`, 88.91 MB)

```bash
curl -fsSL https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2/install-arm64.sh | bash
```

The installer checks the package and extracted executable, installs `~/.local/bin/milvus` and starts the service. When you see `"ready":true`, connect to `http://127.0.0.1:19530`. If another version is installed, back up your data and test under a fresh account. See [signature verification](release/signing/README.md) and [platform limits and optional resources](release/README.md).

To build on Linux x86-64, prepare the [build environment](BUILD.md#prerequisites) and run `make install` or use the [source installer](install.sh).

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
