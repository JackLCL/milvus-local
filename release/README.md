# Linux developer preview

Milvus Local 3.0.8-local.3 runs Milvus 3.0.8 in one process. Installation and [the curl quickstart](../README.md#try-a-vector-search) require no Python environment, Docker or compiler. The [quickstart](../README.md#install-and-start) detects the Linux architecture, verifies the matching release installer and starts a persistent service on the loopback interface. The [launcher on main](../install-linux.sh) is separate from the signed release files listed below. See [JSON output for automation](../installer/README.md) and [independent signature verification](signing/README.md).

| Linux host | Installer | Download | Installed executable |
|---|---|---:|---:|
| x86-64 | install.sh | 89,793,728 bytes | 621,624,920 bytes |
| ARM64 | install-arm64.sh | 88,948,904 bytes | 546,717,104 bytes |

Use Linux with 4 KiB pages, a user-owned executable home directory, an executable temporary directory, kernel support for memfd and execution through /proc/self/fd. Start with 2 GiB of free space for a small trial. Data, indexes, logs and optional resources need additional space. The ARM64 package was tested in Linux on Apple Silicon using hardware virtualization. It requires a Linux guest on macOS. Results do not establish compatibility with every board or sandbox.

## Manual and offline installation

The [Linux download page](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux) has one `.run` per architecture and a `SHA256SUMS` file for those two packages. Download just the package for your CPU. To check the download against this list, put both files in a new directory and run `sha256sum --check --ignore-missing SHA256SUMS` there.

For offline setup, also get the matching installer from the [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3). [Verify the package and installer](signing/README.md#verify-a-manual-download) before transferring them together. Run `bash install.sh --json` on x86-64 or `bash install-arm64.sh --json` on ARM64 from that directory. Both installers accept `--source` followed by a directory or HTTPS mirror.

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
