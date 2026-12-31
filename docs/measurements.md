# Milvus Local and Standalone on one host

[简体中文](measurements.zh-CN.md) · [Back to README](../README.md)

We compared **Milvus Local v3.0.8-local.2** with **Milvus Standalone 3.0.8** running under Docker Compose. Local ran first in trial 1. Standalone ran first in the remaining trials. Every run used an empty data directory, identical vectors and the same queries.

Charts use the arithmetic mean of both trials.

## Download and throughput

![Download size, empty RSS, writes, searches and primary key lookups. The linked report lists all values.](comparison.png)

| Metric | Milvus Local | Standalone |
|---|---:|---:|
| Download size (MB) | 162.55 | 624.52 |
| Empty RSS (MiB) | 126.4 | 535.1 |
| Single inserts (rows/s) | 254 | 552 |
| Batch inserts · 200 rows (rows/s) | 11,288 | 20,726 |
| Vector search · Top 10 (QPS) | 271.2 | 267.5 |
| Primary key lookup (QPS) | 456.2 | 430.9 |

Both deployments verified all 10,000 vectors and achieved 100% Recall@10. Single-client vector search throughput was similar. Standalone handled writes faster.

## Request latency and resources

![P95 read and write latency, idle CPU and memory after verification. See the table below.](latency.png)

| Metric | Milvus Local | Standalone |
|---|---:|---:|
| Single insert P95 (ms) | 5.77 | 2.09 |
| Batch of 200 P95 (ms) | 24.29 | 11.85 |
| Search P95 (ms) | 4.67 | 4.48 |
| Lookup P95 (ms) | 2.98 | 2.76 |
| Idle CPU (% core) | 2.82 | 3.89 |
| RSS after verification (MiB) | 309.3 | 793.4 |
| HNSW build (s) | 2.75 | 3.89 |
| Load collection (s) | 0.93 | 1.74 |
| Recall@10 (%) | 100 | 100 |

Averages use full-precision values. Each P95 is the 95th percentile of request durations in a single trial. The summary reports the mean of the two per-trial P95s.

## Per-trial results

<details>
<summary>Trial 1</summary>

| Metric | Milvus Local | Standalone |
|---|---:|---:|
| Empty RSS (MiB) | 127.3 | 532.1 |
| Single inserts (rows/s) | 259 | 546 |
| Batch inserts · 200 rows (rows/s) | 11,111 | 20,123 |
| Vector search · Top 10 (QPS) | 273.0 | 271.8 |
| Primary key lookup (QPS) | 474.6 | 413.4 |
| Single insert P95 (ms) | 5.28 | 2.11 |
| Batch of 200 P95 (ms) | 24.68 | 12.64 |
| Search P95 (ms) | 4.59 | 4.16 |
| Lookup P95 (ms) | 2.72 | 2.99 |
| Idle CPU (% core) | 2.87 | 3.82 |
| RSS after verification (MiB) | 312.7 | 770.4 |
| HNSW build (s) | 2.82 | 3.89 |
| Load collection (s) | 0.82 | 1.84 |
| Recall@10 (%) | 100 | 100 |

</details>

<details>
<summary>Trial 2</summary>

| Metric | Milvus Local | Standalone |
|---|---:|---:|
| Empty RSS (MiB) | 125.5 | 538.1 |
| Single inserts (rows/s) | 248 | 558 |
| Batch inserts · 200 rows (rows/s) | 11,466 | 21,328 |
| Vector search · Top 10 (QPS) | 269.4 | 263.2 |
| Primary key lookup (QPS) | 437.7 | 448.5 |
| Single insert P95 (ms) | 6.25 | 2.07 |
| Batch of 200 P95 (ms) | 23.89 | 11.06 |
| Search P95 (ms) | 4.75 | 4.81 |
| Lookup P95 (ms) | 3.23 | 2.53 |
| Idle CPU (% core) | 2.77 | 3.96 |
| RSS after verification (MiB) | 305.9 | 816.4 |
| HNSW build (s) | 2.67 | 3.89 |
| Load collection (s) | 1.03 | 1.63 |
| Recall@10 (%) | 100 | 100 |

</details>

## How download size was measured

Local uses the self-extracting package produced by the default source build with native libraries from the official CPU image. The comparison measures the output package. Building it requires separate downloads. Standalone uses compressed layer sizes from the three Linux x86-64 image manifests. The cold pull has 32 unique layers after deduplication by digest. One MB is 1,000,000 bytes.

| Image | Layers | Compressed bytes |
|---|---:|---:|
| `milvusdb/milvus:v3.0.8` | 9 | 537,496,717 |
| `quay.io/coreos/etcd:v3.5.25` | 14 | 24,395,769 |
| `milvusdb/minio:RELEASE.2024-12-18T13-15-44Z` | 9 | 62,629,729 |
| **Total** | **32** | **624,522,215** |

This counts the runtime package and image layers only. It excludes helper scripts, manifests, configuration, transport overhead, on-demand models, backup tools and the Docker engine. Cached layers reduce the transfer.

## Workload

- Both deployments ran sequentially on a 16-thread Linux x86-64 host with matching Go, OpenMP and OpenBLAS settings. One synchronous PyMilvus 3.0.7 client ran the workload. This measures a single client's experience. Peak concurrent throughput may differ.
- Each trial wrote 200 individual rows followed by 49 batches of 200 rows for a total of 10,000. Each row had a primary key, label and 384-dimensional float32 vector. Write timing ended at acknowledgement. Flush, index building and loading were timed separately. Batch throughput counts rows per second. Batch P95 measures a full request.
- Vector searches used HNSW, COSINE, M=16, efConstruction=128, ef=128 and a limit of 10. Each read phase used 16 warmups followed by 256 timed, strongly consistent requests. We checked recall against exact cosine search and verified all IDs, labels and vectors.
- Empty RSS was sampled 30 seconds after readiness. CPU usage was averaged over the following 30 seconds, with 100% equal to one logical CPU. We sampled RSS again after verifying the rows. Standalone sums the three services and excludes the Docker daemon. Shared pages can count more than once.
- [See the SDK workload](../tests/performance/README.md)

## Runtime footprint

The default build uses the native libraries from the Milvus 3.0.8 CPU image. See the [build prerequisites](../BUILD.md#prerequisites) for the compiler host.

| Linux x86-64 | Observed in testing |
|---|---|
| Installed size | One 958 MB executable |
| Smallest tested startup environment | **1 CPU, 512 MiB RAM, 2 GiB workspace**, no swap |
| Empty database restart | **1.29 seconds** from running `milvus` to CLI readiness on a 16-thread host |
| Idle CPU | 2.82% of one logical CPU |

The small environment completed installation, a REST call, shutdown and restart. Allow additional space for data and backups.
