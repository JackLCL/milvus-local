# Compare search and data operations

These checks use [the SDK tests](../../../tests/sdk/), [Lingua tests](../../../tests/lingua.py) and [field matrix](../../../benchmark/field_matrix.py) to compare Milvus Local with Milvus Standalone 3.0.8. Follow the [test host setup](../README.md#prepare-the-test-host) for the local images, executable, language resources, Python 3.11 SDK environment and Linux namespaces. Use only the disposable fixtures created by the suite.

From `experiments/c2_acceptance/features`, choose a new output directory.

```bash
out="$PWD/../../../.cache/accept/features/run-$(date +%s)"
bash run.sh "$out"
```

Each group starts with fresh databases. Local runs in a private network with a temporary home. For `core` and `advanced`, [network.sh](network.sh) allows outbound access for an uncached first Lingua request. The Compose fixture starts the official three-container deployment and checks for RocksMQ. Cleanup removes the test directories, containers, networks and volumes.

## Test groups

| Group | Coverage |
| --- | --- |
| `core` | Reads, writes, vector fields, vector and hybrid search, snapshot creation and restore, snapshot export objects and Parquet import. Analyzer checks first start Local with defaults and then give another fresh instance a verified model file URL. Results with a configured model are recorded separately. Snapshot export checks the manifest, objects and source rows. The [migration suite](../README.md#read-the-evidence) verifies end-to-end backup restoration. |
| `extra` | Scalar indexes, complex filters, sorting, aggregation, search iteration, grouping, partial updates, memory mapping and index types. Index cases use 2,112 rows to check index status and indexed and pending row counts. Approximate indexes also check the positions of four known samples in the top ten. This is a functional check with no estimate of production recall. |
| `advanced` | Pinyin, three text analyzers, creating a collection with explicit Lingua and an empty cache, type errors, spatial relations, timestamps with time zones, MinHash, arrays of structs and adding, changing and dropping fields. |

Run all three groups for acceptance. For diagnosis, set `FEATURES_GROUPS` to `core`, `extra` or `advanced` and choose a fresh output directory each time. [cases.json](cases.json) lists the expected cases.

## Review the results

Each group writes two JSONL files and logs. Use `matrix.csv` to compare assertions, error codes, elapsed times and request names. Timings include fixture setup, waits and retries, so use separate benchmarks for performance comparisons.

- `results.json` contains paired cases and timing data.
- `local.json` and `compose.json` contain results with timing and request lists removed.
- `diff.json` lists differences, missing or unplanned cases and failures.

Recorded gRPC method names can include implicit SDK calls, polling and failed requests. A method name alone cannot establish full functional coverage. This list excludes streaming RPCs and REST routes.

For an offline review of all six JSONL files from a full suite run, use `python3 -B report.py "$out"`. The report reads the executable digest from `identity.json` in the parent results directory. For a standalone feature run, supply `C2_SHA` from the matching trusted build manifest.

```bash
C2_SHA=$(python3 -BS -c 'import json; print(json.load(open("../../../out/manifest.json"))["sha256"])') \
  python3 -B report.py "$out"
```

Exit code 0 requires a complete match. Code 2 means a missing, unexpected, failed or differing case. Environment and file format problems can exit with code 1. The report preserves differences caused by missing models. Matching errors pass only when the case explicitly checks the expected rejection.
