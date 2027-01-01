# Milvus Local

**Run Milvus on Linux with one command. No Docker, no Python, no compiler.**

## Install and start

```bash
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/install-linux.sh | bash
```

**Under 90 MB to download.** The installer selects Linux x86-64 (89.79 MB) or ARM64 (88.91 MB), verifies the package and starts Milvus. One process handles the database, metadata and object storage. There are no other services to set up.

Look for these two lines in the output.

```text
Endpoint  http://127.0.0.1:19530
Ready     true
```

## Check with curl

List collections directly over HTTP. Use the printed endpoint if it differs from the default.

```bash
curl -fsS http://127.0.0.1:19530/v2/vectordb/collections/list -d '{}'
```

A fresh database returns `{"code":0,"data":[]}`. You can now use the REST API or connect a standard Milvus SDK.

[![One command installs Milvus Local, curl checks the database, and two commands stop and restart it.](docs/milvus-local-demo.gif)](docs/milvus-local-quickstart.mp4)

[Watch the short demo](docs/milvus-local-quickstart.mp4) · [Download the Linux preview](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.2) · [Verify signatures](release/signing/README.md)

## Stop and start

```bash
~/.local/bin/milvus status   # Check the running instance
~/.local/bin/milvus stop     # Stop and keep the data
~/.local/bin/milvus          # Start again
```

Data stays in `~/.milvus/data` by default. Running `milvus` again reuses the existing process. For scripts, `~/.local/bin/milvus status --json` returns `ready`, `uri` and `pid`. If the port is busy, run `MILVUS_LOCAL_PORT=auto ~/.local/bin/milvus --json` and use the returned `uri`.

## Try a vector search

Try a search with two vectors. No embedding model or API key is required. The same endpoint works for image search, agent memory and RAG.

<details>
<summary><strong>Use curl</strong> · Create a collection, insert two vectors and find the closest match</summary>

Run this block in Bash against your local test instance. Replace the address if you selected a different port.

```bash
api=http://127.0.0.1:19530/v2/vectordb
name="demo_$$_$RANDOM"
json='Content-Type: application/json'

curl -fsS "$api/collections/create" -H "$json" -w '\n' -d @- <<JSON
{"collectionName":"$name","dimension":2,"metricType":"COSINE","autoID":false}
JSON

curl -fsS "$api/entities/insert" -H "$json" -w '\n' -d @- <<JSON
{"collectionName":"$name","data":[{"id":1,"vector":[1,0]},{"id":2,"vector":[0,1]}]}
JSON

curl -fsS "$api/entities/search" -H "$json" -w '\n' -d @- <<JSON
{"collectionName":"$name","data":[[1,0]],"limit":1,"consistencyLevel":"Strong"}
JSON
```

Check for `"code":0` in each response. The insert returns `"insertCount":2`. The search returns **ID 1** because its vector matches the query exactly.

To remove just this demo collection, run this in the same shell.

```bash
curl -fsS "$api/collections/drop" -H "$json" -d "{\"collectionName\":\"$name\"}"
```

</details>

<details>
<summary><strong>Use PyMilvus</strong> · Optional Python client</summary>

The [Python example](examples/search.py) runs the same search in a temporary collection and removes it when done. Only this client needs Python.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install pymilvus==3.0.7
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/examples/search.py | python
```

```text
Inserted: 2
Closest ID: 1
```

For a custom endpoint, replace the final `python` with `python - --uri http://127.0.0.1:29530` using your actual port.

</details>

## Runtime footprint

| Linux architecture | Download | Installed executable |
|---|---:|---:|
| x86-64 | 89.79 MB | 621.45 MB |
| ARM64 | 88.91 MB | 546.45 MB |

On Linux x86-64, an empty database used **131.4 MiB of resident memory** on average in our [two test runs](docs/measurements.md).

This [developer preview](release/README.md) runs Milvus 3.0.8. Use Bash, curl, a Linux kernel with 4 KiB pages and a home directory that allows executables. Allow space for data, indexes and logs. [Language resources](release/README.md#optional-features) and [backup tools](migration/MILVUS_BACKUP.md) download only when used.

[Install offline](release/README.md) · [Back up and migrate](migration/MILVUS_BACKUP.md)

## For developers

[Build from source](BUILD.md) · [Engine design](engine/README.md) · [Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/JackLCL/milvus-local/issues)
