# Milvus Local v3.0.8-local.3 on Linux

[Install and start](../README.md#install-and-start) · [Reproduce the benchmark](../tests/performance/README.md#measure-the-linux-x86-64-installer)

## Smallest tested configuration

**1 vCPU · 1 GB RAM · 1 GB free disk** was enough to install the published .3 package, start Milvus, insert two vectors, search, restart and retrieve the same ID again. Use this as a starting point for the [curl example](../README.md#try-a-vector-search). Larger collections and index builds need additional resources.

Both Linux guests used one vCPU, 953 MiB of RAM (under 1 GB), 4 KiB pages and no swap. We kept the verified manual installer, executable, temporary files, database and logs on a separate ext4 disk. The disk budget excludes Linux itself. Both guests returned ID 1 before and after a restart.

| Guest | Milvus disk | Free after search |
|---|---:|---:|
| x86-64, Ubuntu 24.04 under KVM | 1,000,000,000 bytes | 225 MB |
| ARM64, Linux 6.8 on Apple Silicon | 999,292,928 bytes | 300 MB |

We tested a fresh install with two 2D vectors. The following performance results use a much larger machine.

## Single-client benchmark on Linux x86-64

The [Linux x86-64 installer](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/milvus-amd64.run) is **89.80 MB** (89,798,080 bytes). It expands to one **621.62 MB** executable (621,624,920 bytes). One MB is 1,000,000 bytes. One MiB is 1,048,576 bytes.

| Metric | Trial 1 | Trial 2 | Mean |
|---|---:|---:|---:|
| Extraction (s) | 3.120 | 3.070 | 3.095 |
| Launch to ready (s) | 1.061 | 1.037 | 1.049 |
| Empty server RSS after 30 s (MiB) | 147.6 | 146.2 | 146.9 |
| Empty server RSS after 60 s (MiB) | 160.1 | 159.3 | 159.7 |
| Idle CPU (% of one logical CPU) | 1.47 | 1.63 | 1.55 |
| Single inserts (rows/s) | 158 | 142 | 150 |
| Batch inserts, 200 rows (rows/s) | 13,472 | 13,357 | 13,415 |
| Top 10 vector searches (queries/s) | 754.6 | 761.4 | 758.0 |
| Primary key lookups (queries/s) | 1,301.0 | 1,321.2 | 1,311.1 |
| Recall@10 (%) | 100.000 | 100.000 | 100.000 |
| Single insert P95 (ms) | 8.91 | 9.11 | 9.01 |
| Batch of 200 P95 (ms) | 19.26 | 21.62 | 20.44 |
| Search P95 (ms) | 1.77 | 1.57 | 1.67 |
| Lookup P95 (ms) | 0.99 | 0.92 | 0.95 |
| Flush (s) | 1.514 | 1.514 | 1.514 |
| Build HNSW (s) | 3.804 | 3.819 | 3.811 |
| Load collection (s) | 1.239 | 1.036 | 1.137 |
| RSS after checking 10,000 rows (MiB) | 362.2 | 365.8 | 364.0 |

Each mean uses the two unrounded measurements. We calculated P95 within each trial. These results cover one client and one x86-64 server. ARM64 throughput, concurrent clients and Standalone were outside the scope of these trials.

## How we measured

- We ran two fresh instances in sequence on an AMD Ryzen AI Max+ 395 with 16 cores, 32 logical CPUs, 61.4 GiB of RAM and ext4 on NVMe. The host ran Ubuntu 26.10 with Linux 7.3.0-23-generic. We used the default server settings in separate data directories on private loopback ports.
- We verified the package against `release/linux-installers.sha256` and the executable against `build/compact/lock.json`. We timed extraction to a fresh path and startup of the verified executable until the CLI reported ready. These intervals exclude network transfer and separate checksum checks. We left the OS cache intact.
- We confirmed the database was empty, closed the client and sampled the server process's resident set size (RSS) after 30 and 60 seconds. We measured CPU usage between those samples. The client is excluded.
- One synchronous PyMilvus 3.0.7 client on Python 3.11.15 wrote 200 individual rows followed by 49 batches of 200. Each row contained an ID, a label and a synthetic 384-dimensional float32 vector generated with NumPy 2.4.6 and seed 818. We timed inserts through acknowledgement and measured flush, index build and load separately.
- We used HNSW with cosine similarity, M=16, efConstruction=128 and ef=128. After 16 warmups per operation we measured 256 strongly consistent searches and 256 primary key lookups. Recall@10 compares the returned IDs with exact float64 cosine results. Both trials verified all 10,000 IDs, labels and vectors and stopped cleanly.

---

## Historical comparison of v3.0.8-local.2 and Standalone

The tables and charts below compare .2 and Standalone in a different VM. Compare the two deployments within this section only.

[Reproduce this comparison](https://github.com/JackLCL/milvus-local/blob/0b8a07b75dc6a9dd2f1285b71f9ee539867418ff/tests/performance/README.md#compare-the-linux-x86-64-release-with-standalone)

The [Milvus Local v3.0.8-local.2 release](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.2) is **89.79 MB** to download. On the same machine, an empty Local instance used **131.4 MiB** of resident memory on average. The three services in Milvus Standalone 3.0.8 used **522.9 MiB** together.

Standalone handled writes faster and served more vector searches per second. Both deployments returned the exact top 10 neighbors for every measured query. These results cover two trials with a single client on x86-64. Performance on ARM64 and under concurrent load can differ.

### Download and startup

| Linux x86-64 | Milvus Local | Standalone with Docker Compose |
|---|---:|---:|
| Cold download (MB) | 89.79 | 624.52 |
| Empty database RSS after 30 s (MiB) | 131.4 | 522.9 |
| Empty database RSS after 60 s (MiB) | 136.1 | 553.1 |

The Local package expands to one **621.45 MB** executable. Extraction took **3.371 s** on average. Starting the verified executable with an empty data directory took **0.884 s** on average until the CLI reported ready. Neither interval includes network transfer or the separate executable checksum check. We did not time the full installation or Standalone startup.

<details>
<summary>How we counted download bytes</summary>

For Local we used the published `milvus-local-v3.0.8-local.2-linux-amd64.run` file (89,790,936 bytes). Its size and SHA-256 match the [compact build lock](https://github.com/JackLCL/milvus-local/blob/v3.0.8-local.2/build/compact/lock.json). A [default build from source](../BUILD.md) uses different native libraries.

For Standalone we added the compressed layer sizes from the three Linux x86-64 image manifests, counting each digest once.

| Image | Unique layers | Compressed bytes |
|---|---:|---:|
| `milvusdb/milvus:v3.0.8` | 9 | 537,496,717 |
| `quay.io/coreos/etcd:v3.5.25` | 14 | 24,395,769 |
| `milvusdb/minio:RELEASE.2024-12-18T13-15-44Z` | 9 | 62,629,729 |
| **Total** | **32** | **624,522,215** |

One MB is 1,000,000 bytes. One MiB is 1,048,576 bytes. These counts exclude installer scripts, manifests, configuration, transport overhead, optional resources, backup tools and Docker Engine. Cached layers reduce the transfer.

</details>

### Throughput

![Cold download size, empty database memory and single-client throughput on Linux x86-64](comparison.png)

| Metric | Milvus Local | Standalone |
|---|---:|---:|
| Single inserts (rows/s) | 110 | 663 |
| Batch inserts, 200 rows (rows/s) | 7,388 | 34,057 |
| Vector search, Top 10 (QPS) | 346.0 | 388.5 |
| Primary key lookup (QPS) | 592.5 | 552.3 |
| Recall@10 (%) | 100.000 | 100.000 |

### Request latency and resources

![Write and read latency, idle CPU and memory after checking all 10,000 vectors](latency.png)

| Metric | Milvus Local | Standalone |
|---|---:|---:|
| Single insert P95 (ms) | 14.51 | 1.65 |
| Batch of 200 P95 (ms) | 34.98 | 6.66 |
| Search P95 (ms) | 3.50 | 3.00 |
| Lookup P95 (ms) | 2.09 | 2.11 |
| Idle CPU (% of one core) | 4.30 | 5.70 |
| RSS after verification (MiB) | 316.8 | 787.3 |
| Flush (s) | 1.53 | 1.51 |
| HNSW build (s) | 4.40 | 2.64 |
| Load collection (s) | 0.85 | 1.96 |

Each value is the arithmetic mean of the two unrounded trial results. For P95 latency, we computed the 95th percentile within each trial and then averaged those two percentiles.

### Test conditions

- We ran both deployments in the same Ubuntu Linux 6.8 KVM guest with 16 vCPUs, 24 GiB of RAM and an ext4 filesystem on NVMe-backed storage. Each vCPU was pinned to a separate physical core of an AMD Ryzen AI Max+ 395.
- Trial 1 ran Local first. Trial 2 ran Standalone first. Only one deployment ran at a time, each with fresh storage. Local ran as one process. Standalone ran Milvus, etcd and MinIO under Docker Engine 29.1.3 and Compose 2.40.3. Both Milvus servers used `GOMAXPROCS=3`, `OMP_NUM_THREADS=2` and `OPENBLAS_NUM_THREADS=1`.
- We checked that the database was empty, waited 30 seconds and sampled resident set size (RSS). We measured idle CPU over the next 30 seconds, where 100% equals one logical CPU. Standalone totals include all three services and exclude Docker Engine. RSS can count shared pages more than once.
- One synchronous PyMilvus 3.0.7 client used the same vectors and queries in every run. It inserted 200 individual rows followed by 49 batches of 200. Each row contained an ID, a label and a 384-dimensional float32 vector. Write timing ended at acknowledgment. Batch latency measures a whole request. We timed flush, index build and load separately.
- Searches used HNSW with cosine similarity, `M=16`, `efConstruction=128`, `ef=128` and a limit of 10. For both vector search and primary key lookup, the client sent 16 warmup requests followed by 256 timed requests with strong consistency.
- We compared search results with exact cosine search and verified all 10,000 IDs, labels and vectors in each run. We sampled RSS again after this check.

<details>
<summary>Per-trial results</summary>

| Metric | Local 1 | Standalone 1 | Local 2 | Standalone 2 |
|---|---:|---:|---:|---:|
| Empty RSS at 30 s (MiB) | 132.2 | 521.3 | 130.6 | 524.4 |
| Empty RSS at 60 s (MiB) | 136.6 | 553.1 | 135.6 | 553.2 |
| Idle CPU (% of one core) | 4.17 | 5.99 | 4.43 | 5.42 |
| Single inserts (rows/s) | 108 | 660 | 111 | 666 |
| Single insert P95 (ms) | 15.07 | 1.65 | 13.94 | 1.64 |
| Batch inserts, 200 rows (rows/s) | 7,374 | 33,712 | 7,402 | 34,403 |
| Batch of 200 P95 (ms) | 33.97 | 6.87 | 36.00 | 6.45 |
| Flush (s) | 1.53 | 1.51 | 1.52 | 1.51 |
| HNSW build (s) | 5.12 | 2.72 | 3.68 | 2.56 |
| Load collection (s) | 0.85 | 2.06 | 0.86 | 1.85 |
| Vector search, Top 10 (QPS) | 353.5 | 402.0 | 338.5 | 375.0 |
| Search P95 (ms) | 3.50 | 2.80 | 3.50 | 3.21 |
| Primary key lookup (QPS) | 548.8 | 563.5 | 636.2 | 541.0 |
| Lookup P95 (ms) | 2.20 | 2.10 | 1.98 | 2.12 |
| Recall@10 (%) | 100.000 | 100.000 | 100.000 | 100.000 |
| RSS after verification (MiB) | 312.1 | 791.7 | 321.6 | 782.8 |
| Extract Local package (s) | 3.421 | — | 3.321 | — |
| Start Local executable (s) | 0.937 | — | 0.830 | — |

</details>
