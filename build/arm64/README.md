# Linux ARM64 installer, 3.0.8-local.3

This recipe builds the self-extractor and encoder from source and assembles the Linux ARM64 single-file runtime from pinned binary components. It targets **only** the ARM64 on-demand build in `manifest.json`. It checks all component digests, the complete executable, 17 compressed streams, the static decoder and the final package. It does not rebuild the Go binaries or native runtime libraries from upstream source.

## Inputs and reproduction

Use a Linux x86-64 build host. The reference environment uses Ubuntu 20.04, GCC 9, GNU binutils, xz-utils and liblzma-dev 5.2.4, Python 3.11 with NumPy 2.4.6, bash, dpkg-deb and coreutils. Use curl for optional package retrieval. Allow several GiB of working space and memory. Work in a fresh private directory on an executable filesystem.

1. Supply the 92 files in `manifest.json` as a flat directory named `parts`. For an independent packaging check, extract these from an authenticated, already expanded Linux ARM64 executable. The split command checks its SHA-256 before writing any files.
2. Supply the 14 Ubuntu packages named in `cross.lock` and `target.lock` in `debs`. The optional fetch command uses official Ubuntu mirrors. If a revision has rotated off the mirror, obtain that exact package from a trusted archive and check its digest. Packages are extracted locally. No installation or maintainer scripts are required.
3. Run the build offline. The build directory must not exist beforehand. The build produces the original `out/install.run`, the self-installing `out/milvus-arm64.run` and the identical expanded executable `out/milvus`. Use the full repository checkout for the shared installer header. Set `WORKERS=1` to reduce peak build memory.

```sh
cd build/arm64
python3 -IBS image.py split /path/to/verified/arm64/milvus parts
mkdir -m 700 debs
bash toolchain.sh debs --fetch
WORKERS=3 bash build.sh parts debs out
```

Check the installer on an ARM64 Linux host or with QEMU user mode. Supply a new output path inside a private directory without symlinks. Authenticate the entire installer before execution.

```sh
cd out
qemu-aarch64 -cpu cortex-a76 ./install.run ./decoded
cmp milvus decoded
mkdir -m 700 qa-home
HOME="$PWD/qa-home" qemu-aarch64 -cpu cortex-a76 ./decoded version --json
```

## Runtime and provenance

The 64 KiB-aligned executable contains the Local CLI, a modified glibc loader, the folded Milvus 3.0.8 Go server and runtime libraries. There are 192 virtual paths over 91 embedded ELF files plus the launcher. Source lineage starts at Local commit `0b8a07b75dc6a9dd2f1285b71f9ee539867418ff` and Milvus commit `5cb562accd9a7228bda1a4310f00171f3aee2547`. The ARM64 image manifest for `milvusdb/milvus:v3.0.8` is `sha256:7296f85ab4ac40032fcce6a0107e915e35ac5ba078a60c879fe65b8fb68aaec7`. Stock image files alone are insufficient. Inputs include a modified loader, compact Knowhere and storage builds and a core with optional language resources separated. The CLI contains release notices and the storage library uses the standard XML catalog URI. See the accompanying third-party notices and loader source.

Use Linux ARM64 with **4 KiB kernel pages** (`getconf PAGESIZE` should print `4096`), procfs, memfd support, permission to execute the runtime and a writable private home. The 64 KiB value above refers to ELF alignment. The decoder uses a 128 MiB dictionary. The external language identification model and Japanese and Korean dictionaries have separate checksums in `resources.sha256`. Verify and provision them before offline use of those features. They are excluded from the installer size. This profile does not produce a native macOS executable.
