# Build and verify Milvus Local

To run Milvus locally, use the [one-command Linux install](README.md#install-and-start) on x86-64 or ARM64. The prebuilt packages and the [curl example](README.md#check-with-curl) require neither Python nor Docker.

This guide builds the Linux x86-64 v3.0.8-local.3 development package from Milvus 3.0.8. The default build uses the stock native libraries and produces a larger package than the [compact .2 release](build/compact/README.md). For the YAML CLI, keep the modules pinned in `go.mod` and `go.sum` available to the compiler, including `gopkg.in/yaml.v3` v3.0.1. The Local revision appears in `milvus version` and `local_version` in JSON. SDKs continue to see the upstream core version. Release tags use `v<core>-local.<revision>`.

## Prerequisites

The tested build host uses Ubuntu 20.04 amd64 with 4 KiB pages, GCC and G++ 9.4, GNU binutils 2.34, GNU make 4.2, GNU tar, gzip, Linux headers, libc development headers, pkg-config, Perl, m4, libsigsegv, patch, curl, Git, dpkg-dev, flock, xz-utils, liblzma-dev and libssl-dev with the OpenSSL 1.1 static archives. Use Python 3.11 as `python3`, Go 1.26.12 and uv. Allow several GiB for compiler memory and tens of GiB of free disk for sources, caches and intermediate files.

The native input step needs Docker on the build host. It reads a digest-pinned Linux AMD64 Milvus image. Running the installed database needs neither Docker nor a compiler. The kernel must allow memfd and execution via `/proc/self/fd`.

## Compile and install

From a clean checkout in a private directory, run the following command.

```bash
make install
```

This runs `make build`, verifies `out/SHA256SUMS`, and runs the generated installer. Build logs go to stderr. Use `make status`, `make stop` or `make start` in this directory to manage the installed service without changing your PATH. For a package only, run `make build`.

The build checks the compressed package by extracting it in a fresh directory and comparing the output byte for byte. The generated installer checks the input and the final executable. It refuses to replace another build silently. Use an isolated home to test a different revision. The [installer guide](installer/README.md) describes local paths and mirrors.

## Inputs and reproducibility

- [core.lock](core.lock) identifies the Milvus source tree. The [engine build](engine/README.md) applies its changes in `.cache` and compiles the Go server with paths trimmed. The original Milvus tree is untouched.
- [build/native.sh](build/native.sh) downloads pinned source inputs, rebuilds the [modified loader](native/rtld/README.md), takes the unmodified Intel SVS shared library from [the upstream release](https://github.com/intel/ScalableVectorSearch/releases/tag/v0.5.1), and retains its terms. [The image manifest](build/image-inputs.json) pins the other native libraries. They come from the official CPU image, including the four large C++ libraries. This procedure does not rebuild those libraries from source.
- The native step verifies all 130 headers, prepares the link aliases and extracts the exact Lingua model into the build cache. [Lingua](native/lingua/README.md) and [Milvus Backup](https://github.com/zilliztech/milvus-backup) download on first use by the installed service. They are separate from the initial installation.
- To separate input preparation from compilation, run `bash build/native.sh` once. Copy the verified `.cache/download` directory to the matching build host. Go modules, uv and NumPy must also be available there. A missing or changed pinned input stops the build. Recreating the same inputs requires the documented toolchain.
- For a separately audited rebuild of the native kit, `MILVUS_LOCAL_NATIVE_SHA256` pins the exact archive supplied in `.cache/download`. Only use a digest obtained from an independently trusted build. Unknown native layouts can require a new compression recipe. The default image profile uses bounded XZ blocks for native code.

## Verification

`make test` runs CLI tests and checks the external evidence evaluator. After building, run `python3 -IBS tests/cli/config.py out/milvus` for a live YAML and restart test in a temporary home. It uses only the Python standard library.

Run `make setup` after building to prepare the SDK and services for integration tests. Docker Compose, Node/npm, Java, Maven and access to package registries are required.

Use `make accept` for the same-version Standalone comparison. The [extended tests](experiments/c2_acceptance/README.md) include crash recovery and a constrained disk workload. Only run `make full` on an isolated Linux test machine with cgroups and loopback mount support. Larger builds and workloads need more free space. Read each result, including blocked probes, before drawing conclusions. For the release comparison and the separate Local SDK workload see [performance testing](tests/performance/README.md).

## Distribution

The checkout contains the build scripts, patches and tests. The build generates the installer locally and assembles the native libraries from the pinned inputs described above. Preserve upstream notices. See [loader changes](native/rtld/NOTICE.md) and [source and replacement instructions](native/rtld/README.md).

See [third-party components and licenses](THIRD_PARTY.md) for the terms that apply to each component.

To reproduce the published release, use a clean [v3.0.8-local.2 checkout](https://github.com/JackLCL/milvus-local/tree/v3.0.8-local.2). The release-specific source checksums, installer digests and signing rules remain pinned to that tag. For Milvus Local 3.0.8-local.2, see the [Linux release](release/README.md), [compact x86-64 recipe](build/compact/README.md), and [ARM64 packaging recipe](build/arm64/README.md). Both recipes rely on pinned native inputs. The ordinary source build remains available.
