# Measuring Milvus Local

The [curl quickstart](../../README.md#try-a-vector-search) needs neither Python nor Docker. The benchmarks use Python to generate and verify the workload.

## Measure the Linux x86-64 installer

To reproduce the [Local measurements](../../docs/measurements.md), use Linux x86-64 with 4 KiB pages, an executable work directory, Python 3.11 and uv. Download [`milvus-amd64.run`](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/milvus-amd64.run) and [verify its signature](../../release/signing/README.md#verify-a-manual-download). After verification, return to the checkout containing this guide. From its root, set the download path and choose a new output directory.

```bash
package="$HOME/Downloads/milvus-amd64.run"
chmod 700 "$package"
bash tests/sdk/prepare.sh python
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .cache/testsdk/venv/bin/python -IB \
  tests/performance/paired.py --local-only "$package" .cache/local-01
```

[`paired.py`](paired.py) checks the installer against the [published checksums](../../release/linux-installers.sha256) and the extracted executable against the [build lock](../../build/compact/lock.json). It also accepts the original .3 archive recorded in that lock. The `--local-only` option runs two sequential trials without Docker. Each trial uses a temporary home, an empty data directory and a private loopback port. It stops the process and removes the temporary installation on normal exit.

`environment.json` records versions and hashes. The files `1-local.json` and `2-local.json` contain timings, per-request samples, recall and full dataset checks. For each metric, average the two unrounded trial values. The server RSS measurements at 30 and 60 seconds are `empty_idle.rss30_mib` and `empty_idle.rss_mib`. The extraction and launch times exclude downloads and separate checksum checks.

## Compare the Linux x86-64 release with Standalone

For a paired comparison, use the same package and Python environment on a dedicated host with a local Docker Engine, Docker Compose v2 and permission to read CPU and memory counters for container processes in `/proc`. Run the following in the same shell.

```bash
docker pull milvusdb/milvus:v3.0.8
docker pull quay.io/coreos/etcd:v3.5.25
docker pull milvusdb/minio:RELEASE.2024-12-18T13-15-44Z
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .cache/testsdk/venv/bin/python -IB \
  tests/performance/paired.py "$package" .cache/paired-01
```

Each trial runs Local and Standalone in sequence, reversing the order for the second trial. The runner creates a separate Compose project with fresh storage for each Standalone run. Compare the four result files from the same host and workload.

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

[benchmark/standalone.py](../../benchmark/standalone.py) is a separate 100,000-row concurrency experiment. It runs Local and two Compose stacks with disjoint CPU sets. Use `.cache/testsdk/venv/bin/python -B benchmark/standalone.py --help` to see the CPU and write options. The defaults assume logical CPUs 0 through 15 are available. Use the [paired runner](#compare-the-linux-x86-64-release-with-standalone) to compare the current release with Standalone.
