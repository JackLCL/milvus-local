# Running the default build locally

One run of Milvus Local v3.0.8-local.2, followed by Docker Compose Standalone on the same Linux x86-64 host with 16 logical CPUs. Each deployment started empty. The two runs used identical rows and queries. Both verified every primary key, label and vector. This single-client sample measures a development workload. Throughput varies with concurrency, hardware and index settings.

| Milvus 3.0.8 | Local | Docker Compose Standalone |
|---|---:|---:|
| Empty RSS, MiB · 空库 RSS，MiB | 127.3 | 532.1 |
| Idle CPU, % of one CPU · 空闲 CPU，占单核 % | 2.87 | 3.82 |
| RSS after verification, MiB · 校验后 RSS，MiB | 312.7 | 770.4 |
| Vector search, QPS · 向量检索 QPS | 273.0 | 271.8 |
| Primary key lookup, QPS · 主键查询 QPS | 474.6 | 413.4 |
| Individual inserts, rows/s · 逐条插入，行/秒 | 259 | 546 |
| Batches of 200, rows/s · 批量插入，行/秒 | 11,111 | 20,123 |
| Build HNSW, s · 构建索引，秒 | 2.82 | 3.89 |
| Recall@10, % · 前十召回率，% | 100 | 100 |

We recorded process RSS 30 seconds after startup and CPU time over the next 30 seconds. The Standalone column sums Milvus, etcd and MinIO, excluding the Docker daemon. Shared memory pages can count more than once.

One synchronous PyMilvus 3.0.7 client inserted 200 individual rows and 49 batches of 200, each with a 384-dimensional float32 vector. We timed insertion separately from flush, indexing and loading. Both services used HNSW with cosine similarity, M=16, efConstruction=128 and ef=128. Each read phase used 16 warmups followed by 256 strongly consistent requests. We checked Recall@10 against exact cosine search. See the [SDK workload](../tests/performance/README.md).

The README reports one separate restart of an installed empty database. For the small startup test we pinned one logical CPU, limited memory to 512 MiB without swap and used a 2 GiB ext4 workspace. Both the first start and the restart returned a successful REST collection list. The build, full workload and data backups need additional resources.

## 如何解读

这次对比采用同一台机器，先运行 Local，再启动三个容器。两边依次写入并校验相同的 1 万条向量，使用同一个客户端逐次检索。空库内存按第 30 秒的 RSS 统计，空闲 CPU 按随后 30 秒的平均值统计。容器按进程求和，共享页可能重复计入。结果只代表本次负载，单客户端吞吐和峰值并发能力需分别评估。README 的小配置仅验证安装和重启。
