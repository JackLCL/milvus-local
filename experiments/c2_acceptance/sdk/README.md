# Compare four Milvus SDKs

These contributor tests compare client behavior on Milvus Local and Milvus Standalone 3.0.8. They run against a network-isolated Local process and a fresh three-service Compose deployment with the default RocksMQ. The runner accepts no database URL and removes both fixtures on normal completion, including when individual SDK checks fail.

Follow the [test host setup](../README.md#prepare-the-test-host) for `out/milvus`, the build manifests, cached images and pinned dependencies from `tests/sdk/prepare.sh`. The host must allow private user, network and PID namespaces. Run from the repository root.

```bash
out=$(mktemp -d)
bash experiments/c2_acceptance/sdk/run.sh "$out"
```

The output directory argument is optional. If provided, the directory must be new or empty. The runner prints the path to `result.json`.

| SDK | Version |
| --- | --- |
| Node.js | 3.0.13 |
| Go | 3.0.1 |
| Java | 3.0.15 |
| PyMilvus async | 3.0.7 |

## What the tests cover

Each client performs 19 checks on a dedicated collection. It checks missing collections, creation, a named FLAT index, loading, inserts, exact cosine ranking, filtering, query, get, invalid expressions, upserts, reads after upserts, deletes, reads after deletes, flush, release, reload, reconnect and dropping the collection. Reads use strong consistency. Reconnecting starts a fresh client while the server stays running.

Three more checks per client cover interoperability. Each SDK writes a different row to a shared collection. A control client flushes, releases and reloads the collection. Fresh client processes read all four multilingual labels and compare the ordered search IDs. These Unicode fixtures check text round trips across clients. All four keys exceed JavaScript's safe integer range. Node.js sends decimal strings so each client can compare the exact keys.

The resulting 88 paired checks cover specific behaviors across four clients. Several checks can use the same RPC, and the suite exercises only part of each SDK's API.

## Replay the comparison

[driver.py](driver.py) compares normalized responses from both deployments against each other and independent expected values. A missing result, different outputs, a shared unexpected result, a nonzero client exit or a leftover collection fails the comparison. Startup and cleanup problems are fixture failures.

For an offline replay, set `out` to a disposable copy of a completed output directory and keep the matching build manifest. The first command rewrites `result.json`. The second uses temporary copies of a successful run to test a passing case and five failure modes.

```bash
.cache/testsdk/venv/bin/python -B experiments/c2_acceptance/sdk/driver.py compare "$out"
.cache/testsdk/venv/bin/python -B experiments/c2_acceptance/sdk/test_compare.py "$out"
```
