# Install and start

Run the database and the [REST example](../README.md#try-a-vector-search) with Bash and curl. No Python environment, Docker daemon or compiler is required.

Check the [Linux requirements](../release/README.md#system-requirements) before installing. The [quickstart](../README.md#install-and-start) uses [install-linux.sh](../install-linux.sh) to detect Linux x86-64 or ARM64. It checks the SHA-256 of the selected release installer before running it. The release installer checks the package and the extracted executable. For an existing .2 installation, follow the [upgrade guide](../docs/upgrade.md) first.

Once the server is ready, `milvus` and `milvus status` show the active address.

```text
✓ Milvus is ready at http://127.0.0.1:19530
```

For a manual or offline installation, [download a single self-installing file](../release/README.md#manual-and-offline-installation). The manual installer uses the same executable location and shell setup as the quickstart.

## Use the milvus command

The installer puts the executable in `~/.local/bin`. If your shell already searches this directory, you can start or reuse the server with one word.

```bash
milvus
```

If you see `milvus: command not found`, run this in your current Bash or Zsh terminal.

```bash
export PATH="$PATH:$HOME/.local/bin"
```

For future terminals, add the same line to `~/.bashrc` (Bash) or `~/.zshrc` (Zsh) if your shell does not already add the directory at login. The installer runs in a child shell and leaves your shell profiles unchanged.

If another program uses the same name, check `type -a milvus` and use `~/.local/bin/milvus` explicitly for Milvus Local.

```bash
milvus status   # Check readiness and the endpoint
milvus stop     # Stop and keep your data
milvus          # Start again
```

`milvus status` shows `Milvus is stopped.` when the server is off. If the first readiness check is still pending, it shows `Milvus is starting...`. If a previously ready server fails a check, it shows `Milvus is running but not ready.` Run `milvus logs` to investigate.

For scripts, use `milvus --json` to start or reuse a server and `milvus status --json` to check it without starting it. Check the `ready` field before connecting to `uri`. A successful status command can still report a stopped server. The `cli` field gives the absolute path to the command.

## Install from a script

In Bash, use `pipefail` so that a failed download fails the pipeline even if Bash receives an empty script. Check the exit status and require `ready: true` before using `uri` and `cli` from the JSON output.

```bash
set -o pipefail
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/install-linux.sh | bash -s -- --json
```

`--source` changes where the installer looks for the package. The launcher still fetches the selected installer from GitHub. For a fully offline installation, transfer the [verified self-installing file](../release/README.md#manual-and-offline-installation).

Run `python3 -IBS installer/test_linux.py` from the repository root to test architecture selection and checksum failures offline.

## Choose a port and data directory

See the [configuration guide](../docs/configuration.md) for native Milvus YAML, CLI overrides and configuration precedence.

The default address is `http://127.0.0.1:19530`. Your data stays in `~/.milvus/data` across restarts. If the installer reports `port_unavailable` for the client port, start the installed executable on a free port. This works even before you set up your PATH.

```bash
MILVUS_LOCAL_PORT=auto ~/.local/bin/milvus
```

Use the printed endpoint for the SDK and REST requests. For scripts, add `--json` and read `uri`. Milvus Local remembers the selected port unless you override it in the [configuration](../docs/configuration.md).

To use a separate data directory, set `MILVUS_LOCAL_HOME` to a private absolute path before starting the instance and keep it set for subsequent commands. Back up your data before changing versions.

## Build from source on Linux x86-64

For a prebuilt package, use [install-linux.sh](../install-linux.sh). The root [install.sh](../install.sh) is a developer tool for building v3.0.8-local.3 from source. It checks the platform and build tools, fetches a pinned Git revision into a temporary directory and runs `make install`. The build verifies the package and final executable. Set `TMPDIR` to an executable filesystem with enough room for the build. The temporary checkout is removed on exit. The installed CLI and data stay in your home directory.

Prepare the [build environment](../BUILD.md#prerequisites) before running the source installer.

```bash
set -o pipefail
curl -fsSL https://raw.githubusercontent.com/JackLCL/milvus-local/main/install.sh | bash -s -- --json
```

## Working from a checkout

From the repository root, run `make install` to build, verify, install and start the service. For the [build requirements](../BUILD.md#prerequisites) and package-only workflow see the build guide.

Use `make status`, `make stop` and `make start` from the repository root even when the shell cannot find `milvus`. They print JSON and use the installed executable.

## Test a generated installer

After building the package on Linux x86-64, run these from the repository root.

```bash
python3 -B installer/generate.py
python3 -IBS installer/test.py
```

Generation checks the hashes and lengths of `out/milvus.run` and `out/milvus`
against `release.json` and `manifest.json`. It writes `out/install.sh` with the
package and installed binary checksums pinned. Regenerate after each build.
The test uses temporary homes, ephemeral ports, an isolated HTTP server and
a locally generated HTTPS test certificate. It needs Python 3.8+, Bash,
coreutils, curl and OpenSSL. No existing service or account is required.

## Local release directory

```bash
bash out/install.sh --json
```

The generated shell installer uses the sibling `milvus-local-v3.0.8-local.3-linux-amd64.run`.
Builds also keep the short local name `milvus.run` as a hard link. Local
directories with only the short name still work. A different local release
directory can be passed with `--source /absolute/path/to/release`.

## Testing a generated installer over HTTPS

For a private test mirror, place the trusted generated script alongside its matching versioned
`.run` file. The installer uses the exact filename from `release.json`.
Set the default download directory at generation time for a short piped command.

```bash
python3 -B installer/generate.py --base-url https://downloads.example.org/v3.0.8-local.3
```

From a client, replace the example host with your trusted release host.

```bash
curl -qfsSL --proto '=https' --proto-redir '=https' https://downloads.example.org/v3.0.8-local.3/install.sh | bash -s -- --json
```

A trusted local script can instead download from a mirror with
`bash out/install.sh --source https://mirror.example.org/v3.0.8-local.3 --json`.
HTTP is restricted to literal loopback addresses for local testing.
The package hash protects downloads against changes relative to the script.
Always obtain the script itself from a trusted source.

## Behavior

An exact, user-owned, private executable is reused without downloading the package again. The
installer refuses conflicting files, symlinks and writable shared directories.
It never updates shell profiles. Run `milvus status --json` and
`milvus stop --json` to inspect or stop the service. The default
data home is `~/.milvus`. Omit `--json` for human-readable output.
