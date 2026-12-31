# Four-client SDK parity check

Run `bash experiments/c2_acceptance/sdk/run.sh` from the Milvus Local repository root. An optional first argument names a new or empty output directory. The runner prints the path to `result.json`. Reuse the pinned SDK dependencies prepared by `tests/sdk/prepare.sh` and the built out/milvus executable. The same local images and Compose fixture used by the migration checks must be available. The machine must allow private user and network namespaces.

Each run starts fresh Milvus 3.0.8 services. One is a network-isolated C2 process and the other is the three-service, default RocksMQ Docker Compose deployment. The runner never accepts a database URL. Both fixtures are removed on normal completion, including when individual SDK tests fail.

The four clients use the following versions.

| Client | Version |
| --- | --- |
| Node.js | 3.0.13 |
| Go | 3.0.1 |
| Java | 3.0.15 |
| PyMilvus async | 3.0.7 |

Each client exercises 19 checks on its own named collection. These cover missing collections, creation, named FLAT index, loading, insert, exact cosine ranking, filtering, query, get, invalid expression, upsert, read after upsert, delete, read after delete, flush, release, reload, reconnect, and dropping the collection. The read checks use strong consistency. Reconnecting creates a fresh client without restarting the server.

Three additional checks per client exercise interoperability. Each SDK inserts a different row into one shared collection. A separate control client flushes, releases and reloads that collection. New processes for all four SDKs read all four labels in Chinese and English, then compare the ordered search IDs. All four keys exceed the exact integer range for a JavaScript Number. Node.js passes decimal strings, and the results preserve the full keys. This covers four SDKs × 22 paired checks, not 88 distinct RPCs or the full API of any SDK.

`driver.py compare` reads the two normalized JSON files and compares the two endpoints with each other and with independent expected values. A missing result, unequal outputs, equal but unexpected outputs, nonzero client exit, or leftover collection fails the run. Database startup and teardown problems are reported as fixture failures. To repeat comparison offline in a disposable copy, run `.cache/testsdk/venv/bin/python -B experiments/c2_acceptance/sdk/driver.py compare OUTPUT` from the checkout. This rewrites `result.json` in that directory.

To check the comparator itself, run `.cache/testsdk/venv/bin/python -B experiments/c2_acceptance/sdk/test_compare.py OUTPUT` on a successful fixture directory. It tests a passing report and five failure modes in a temporary copy.
