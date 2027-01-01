# <img src="docs/milvus-icon.svg" alt="" width="36" height="36" align="absmiddle"> Milvus Local

**One binary. One command. Native Milvus.**<br>No Docker. No Python. No compiler. No separate services.

Run the Milvus vector database locally.<br>**Under 90 MB to download.**

Tested on [**1 vCPU · 1 GB RAM · 1 GB free disk**](release/README.md#system-requirements "Smallest tested configuration for the quickstart")

## Install and start

Auto-detects Linux x86-64 or ARM64.

```bash
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/install-linux.sh | bash
```

✓ Milvus is ready at `http://127.0.0.1:19530`

<a name="check-status"></a>`milvus` · `milvus status` · `milvus stop`

[Shell setup](installer/README.md#use-the-milvus-command) · [Upgrade](docs/upgrade.md) · [Linux downloads](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux.1)

![Install Milvus Local on Linux, check its status, stop, start and restart.](docs/milvus-local-demo.gif)

[Download demo (MP4, 24s)](https://raw.githubusercontent.com/JackLCL/milvus-local/main/docs/milvus-local-quickstart.mp4)

<details>
<summary><strong>Manual installation</strong></summary>

Download and [verify](release/signing/README.md#verify-a-manual-download) one installer. Run it in your download directory.

**[Linux x86-64](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/milvus-amd64.run)**

```bash
chmod +x milvus-amd64.run &&
  ./milvus-amd64.run
```

**[Linux ARM64](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/milvus-arm64.run)**

```bash
chmod +x milvus-arm64.run &&
  ./milvus-arm64.run
```

The installer starts Milvus automatically. You can delete the `.run` file. Next time, use `milvus`. If needed, follow the printed [PATH hint](installer/README.md#use-the-milvus-command).

</details>

## Try a vector search

Search two vectors with curl. No API key or embedding model needed.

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

To list collections, including the one you just created, run this in the same shell.

```bash
curl -fsS "$api/collections/list" -H "$json" -d '{}'
```

Remove the demo collection when you are done.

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

## CLI reference

The [Linux installer](#install-and-start) installs **v3.0.8-local.3**. Already on .2? Follow the [upgrade guide](docs/upgrade.md) to keep your data and settings. The installer leaves existing binaries untouched.

| Command | What it does |
|---|---|
| `milvus` | Start Milvus or reuse the running server. |
| `milvus status` | Check readiness and the active endpoint. |
| `milvus stop` | Shut down cleanly and keep your data. |
| `milvus restart` | Stop and start the same instance. |
| `milvus logs` | Print the last 80 lines, up to 64 KiB. |
| `milvus logs -f` | Follow the log across restarts. Press Ctrl-C to exit. |
| `milvus update` | Print [manual upgrade instructions](docs/upgrade.md). On .3, `current` appears without an online version check. |
| `milvus uninstall` | Stop the server and remove the installed runtime. Keep data and the portable executable. |
| `milvus --help` · `milvus version` | List commands or print the Local and Milvus Core versions. |

For [automation](installer/README.md#install-from-a-script), use `milvus --json` at startup or `milvus status --json` at any time. The [JSON output](installer/README.md#use-the-milvus-command) includes readiness, versions, data and log paths, plus the endpoint and PID when running. The default data directory is `~/.milvus/data`.

## Configuration

To change the port, run `MILVUS_LOCAL_PORT=29530 milvus restart`. An explicit YAML port takes precedence over the remembered port on the next start.

Edit `~/.milvus/config.yaml` using native Milvus YAML, or set individual values from the CLI.

```bash
milvus config set proxy.port 29530
milvus config set log.level info
milvus config validate
milvus restart
```

| Command | What it does |
|---|---|
| `milvus config show` | Preview overrides for the next start. |
| `milvus config show --active` | Inspect the settings used at the last successful start of the running server. |
| `milvus config edit` | Edit a temporary copy and validate it before saving. |
| `milvus config set KEY VALUE` | Save one dotted key without rewriting the bundled defaults. |
| `milvus config validate --config ./milvus.yaml` | Check an existing file before use. Omit `--config` to check the default file. |
| `milvus --config ./milvus.yaml` | Start a stopped server with a different YAML file for one launch. |
| `milvus restart --config ./milvus.yaml` | Restart a running server with a different YAML file for one launch. |
| `milvus config reset` | Back up and remove `config.yaml`. Restart to apply. |

See the [configuration guide](docs/configuration.md) for a working YAML example, settings controlled by Local, and setting precedence.

## Runtime footprint

| Linux | Quickstart download | Manual download | Installed executable |
|---|---:|---:|---:|
| x86-64 | 89.79 MB | 89.80 MB | 621.62 MB |
| ARM64 | 88.95 MB | 88.95 MB | 546.72 MB |

In [two x86-64 trials](docs/measurements.md), an empty v3.0.8-local.3 server averaged **146.9 MiB** of resident memory after 30 seconds. Allow more memory and disk space as data and indexes grow.

[System requirements](release/README.md#system-requirements) · [Ports and data](installer/README.md#choose-a-port-and-data-directory) · [Offline install](release/README.md#manual-and-offline-installation) · [Milvus Backup](docs/milvus-backup.md)

## For developers

[Build from source](BUILD.md) · [Engine design](engine/README.md) · [Contribute](CONTRIBUTING.md) · [Report a problem](https://github.com/JackLCL/milvus-local/issues)
