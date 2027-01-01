# Linux developer preview

Milvus Local v3.0.8-local.3 runs Milvus 3.0.8 in one process. The [one-command installer](../README.md#install-and-start) selects the Linux package for your CPU, verifies it and starts Milvus on localhost.

## System requirements

****For a quick test, start with 1 vCPU, 1 GB RAM and 1 GB of free disk space.**** This is the smallest configuration we tested for a fresh install and the [two-vector search](../README.md#try-a-vector-search). The disk budget includes the installer, executable, data and logs on an existing Linux system. Allow extra space for indexes, additional data, optional resources and upgrades. See [how we tested](../docs/measurements.md#smallest-tested-configuration).

- **Platform** — Linux x86-64 or ARM64 with 4 KiB pages. Check `uname -sm` and `getconf PAGESIZE` (expect `4096`). On Apple Silicon, use a Linux VM with 4 KiB pages. Both packages target Linux.
- **Installation** — For the online installer use Bash, curl, standard GNU utilities, SHA-256 via `sha256sum` or OpenSSL, and HTTPS access to GitHub. A verified [manual installer](#manual-and-offline-installation) also works offline.
- **Permissions** — Run as a regular user. Use a private, writable home with no symlinks in the installation path. Allow execution in the installation and temporary directories. The kernel must support executable `memfd` files and execution through `/proc/self/fd`.
- **Network** — Allow local TCP connections on loopback. The client endpoint defaults to `127.0.0.1:19530`. If that port is busy, [choose a free port](../installer/README.md#choose-a-port-and-data-directory). No inbound network access from other machines is needed.

### Package sizes

| Linux host | Manual installer | Manual download | Installed executable |
|---|---|---:|---:|
| x86-64 | [milvus-amd64.run](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/milvus-amd64.run) | 89,798,080 bytes | 621,624,920 bytes |
| ARM64 | [milvus-arm64.run](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/milvus-arm64.run) | 88,953,240 bytes | 546,717,104 bytes |

The [launcher on main](../install-linux.sh) uses the original signed packages. It checks the installer, which checks both the package and the executable. See [scripted installation](../installer/README.md#install-from-a-script) and [independent signature verification](signing/README.md).

## Manual and offline installation

Download the matching `.run` from the [Linux release](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux.1) and [verify the installer](signing/README.md#verify-a-manual-download). The single file works offline. Run the command for your CPU in the download directory.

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

The installer extracts `~/.local/bin/milvus` and starts it. Running it again reuses the same executable and service. You can delete the `.run` file. Run `milvus` to start again or `milvus status` to check readiness. Follow the [shell setup](../installer/README.md#use-the-milvus-command) if your terminal needs a PATH update.

To extract without starting, supply an output filename such as `./milvus-amd64.run ./milvus` in a private directory. An existing, different executable is protected. The [original signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3) still supplies the versioned extractors and matching shell scripts used by curl, strict installation and private mirrors. Both installation methods produce the same executable.

## Upgrading from .2

[Upgrade on the same host](../docs/upgrade.md) using a stopped copy of the old data and a separate .3 instance. The installer refuses to overwrite an existing .2 executable. Keep the original instance for rollback.

## Optional features

Ordinary vector search runs without model downloads. The ARM64 installer uses the [archived language resources](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3) for Lingua and the Lindera Japanese and Korean dictionaries. They download on first use. For a subsequent direct start with uncached resources, run the following commands in the same shell.

```bash
export MILVUS_LOCAL_LINGUA_URL=https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3/lingua-3.0.8-arm64.bin
milvus
```

For offline ARM64 use, place the three verified resource files together and set the variable to the absolute file URL of lingua-3.0.8-arm64.bin. Keep their original names. Lingua adds 93.13 MB of downloads. Japanese and Korean dictionary downloads add 12.09 MB and 23.24 MB respectively. The x86-64 build uses its [own resources](../native/lingua/README.md). Use [Milvus Backup separately](../docs/milvus-backup.md). Back up before changing versions. Testing covers the .2 to .3 procedure above. Recovery after physical power loss and cloud migrations remain untested.

## Developer materials

Use [the compact profile](../build/compact/README.md) for the x86-64 package. For ARM64 see the [binary inputs and encoder](../build/arm64/README.md). The ordinary `make build` target uses the stock image profile. The [GEOS and libiconv relinking kit](relink/README.md) and prebuilt native overlay are x86-64 only. The [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3) includes component notices and sources for both architectures. Preserve the upstream terms, sources and modifications that apply to your build.

Maintainers can use `python3 -IBS release/assemble.py OUT SUPPLEMENTS DEST` with Python 3.11 or newer to stage release assets. OUT is the compact build directory containing milvus.run and the generated metadata. SUPPLEMENTS supplies the native overlay, notices, source archives, relink kit, ARM64 .run and three ARM64 language resources. DEST must be new. Review the staged files and run the [preflight procedure](signing/README.md#maintainer-procedure) before signing.
