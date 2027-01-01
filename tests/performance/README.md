# Measuring Milvus Local

The [curl quickstart](../../README.md#try-a-vector-search) needs neither Python nor Docker. The benchmarks below use Python to generate and verify the workload.

## Compare the Linux x86-64 release with Standalone

Use a dedicated Linux x86-64 machine with 4 KiB pages, an executable work directory, Python 3.11, uv, a local Docker Engine and Docker Compose v2. Use an account that can read CPU and memory counters in `/proc` for the container processes. Download and [verify](../../release/signing/README.md) the [v3.0.8-local.3](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux) amd64 package. From the repository root, set `package` to its absolute path and choose a new output directory.

```bash
package="$HOME/Downloads/milvus-local-v3.0.8-local.3-linux-amd64.run"
chmod 700 "$package"
bash tests/sdk/prepare.sh python
docker pull milvusdb/milvus:v3.0.8
docker pull quay.io/coreos/etcd:v3.5.25
docker pull milvusdb/minio:RELEASE.2024-12-18T13-15-44Z
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .cache/testsdk/venv/bin/python -IB \
  tests/performance/paired.py "$package" .cache/paired-01
```

[paired.py](paired.py) checks the package and extracted executable against the [release lock](../../build/compact/lock.json). It runs two trials in opposite order, with one deployment active at a time. Each run starts empty. The harness creates temporary Local homes, private Compose projects and loopback endpoints and removes them on normal exit. It never connects to an existing Milvus instance.

`environment.json` records versions and digests. Each of the four run files includes request samples, timings, a full vector check and recall. The [published comparison](../../docs/measurements.md) used v3.0.8-local.2 and averages each metric across two trials. For those exact inputs, use the [matching checkout](https://github.com/JackLCL/milvus-local/tree/0b8a07b75dc6a9dd2f1285b71f9ee539867418ff). Download sizes are measured separately from the release asset and image manifests.

## Measure a local build across a restart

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

## Other experiments

[benchmark/standalone.py](../../benchmark/standalone.py) is a separate 100,000-row concurrency experiment. It runs Local and two Compose stacks with disjoint CPU sets. Use `.cache/testsdk/venv/bin/python -B benchmark/standalone.py --help` to see the CPU and write options. The defaults assume logical CPUs 0 through 15 are available. Use the paired runner above to repeat the comparison with the current release.
