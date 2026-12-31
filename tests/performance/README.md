# Milvus Local SDK benchmark

Run on Linux after building `out/milvus.run`, `out/milvus`, `out/manifest.json` and
`out/release.json`. Use the repository's standard Python SDK environment.

```bash
bash tests/sdk/prepare.sh python   # once, if the SDK environment is missing
bash tests/performance/run.sh --samples >out/performance.json
```

Omit `--samples` for summary JSON. A nonzero exit means the run failed. The test
uses a private temporary home under `.cache/` and an ephemeral loopback port.
It inherits the host CPU affinity. It verifies the artifact hashes and sizes,
installs a fresh copy, and measures through the first successful SDK collection
listing. Input verification happens before the timer. Each launch also checks
that reinstalling and starting again preserve the executable and running PID.

One synchronous client writes 200 individual rows and 49 batches of 200 rows.
Each row contains a primary key, label and 384-dimensional float32 vector.
The report separates insert acknowledgements, flush, HNSW build until all
10,000 rows are indexed, and loading. COSINE uses M=16, efConstruction=128,
and search ef=128. After 16 warmups per operation, each phase measures 256
strongly consistent Top10 searches and 256 point lookups. Search recall uses
exact float64 cosine on independently generated queries. Latencies include SDK
result handling. QPS measures serial throughput over the request loop.

The test validates returned IDs, labels and known nearest neighbors, then
compares every vector byte against the source before and after a clean restart.
It records process RSS and CPU over short idle windows and the final data
directory size. CPU is relative to one logical core. The test checks both
service exits and removes the temporary installation. It does not simulate a
power failure or establish a maximum supported capacity.
