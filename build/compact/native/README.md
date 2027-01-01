# Linux amd64 native source replay

This optional step rebuilds two of the four shared libraries pinned by [the compact profile](../lock.json). It requires trusted, prepared dependency packages. The script compiles all 314 translation units from the two upstream archives. No precompiled object files for these units, historical source tree or CMake build directory are used. The generated libraries must match the normalized SHA-256 values in the parent lock file.

| Component | Version | Rebuild |
|---|---|---|
| Common | `5555ae1e9675249963c5ffa27d65e8d0f2de3739` | 18 C++ files plus `aio_context_pool.cc`. Compare immutable CPU variants from OpenBLAS 0.3.30, keep distinct entry points and share 4,189 duplicate bodies. |
| Knowhere | v3.0.21 | 295 units. Use `-Os` with two `-O3` exceptions for `IndexHNSWWrapper.cc` and the Faiss `cppcontrib/knowhere/IndexFlat.cpp`. Recreate three static archives, preserve the 12 direct dependencies and link with garbage collection. |

The [build graph](graph.json) contains the ordered compiler and linker arguments and archive membership. Each input source is checked against [Common](milvus-common.json) or [Knowhere](knowhere.json). The toolchain uses GCC 12.3 from Conda with the package hashes in [toolchain.json](toolchain.json). The [Conan lock](conan.json) contains 29 package revisions, paths and content hashes for 23,167 files and links. Use a matching package provider. A package reference alone does not guarantee availability. Time-dependent Conan metadata is excluded from the content checks.

## Prepare a trusted input directory

Place the following inputs under a separate directory supplied as `--state`. Keep this tree read-only during the run. The script performs no downloads.

- `gcc/` contains the extracted Conda compiler environment and its sysroot.
- `.conan-source/p/b/<key>/p/` contains each extracted Conan package under the key in `conan.json`. CMake 4.2.3 is included as a tool. The program verifies each dependency tree before launching the compiler.
- `cmake-inputs/` contains `milvus-common.tar.gz`, `knowhere.tar.gz` and `svs.tar.gz` from [sources.json](sources.json). Intel SVS is a prebuilt upstream runtime, kept under its own terms. The source archives for Core and Storage are identified for provenance only.

Use an Ubuntu 20.04 amd64 root filesystem with a merged `/usr`, Python 3.8 or later, GNU binutils 2.34 and libaio-dev. The outer host needs Python 3.11, GNU tar and Bubblewrap with user namespaces. Provide the standard image kit from [the main recipe](../README.md). The output path must be new and on a disk with sufficient space. Run this command from the repository root.

```bash
python3 -IBS build/compact/native/reproduce.py \
    --sysroot /path/to/ubuntu20.04 \
    --state /path/to/prepared-inputs \
    --public-build "$PWD/build" \
    --stock /path/to/standard/download/native-linux-amd64-v3.0.8.tar.gz \
    --jobs 4 --out /path/to/new-output
```

Use `--prepare-only` to check the inputs in a separate empty directory or `--component milvus-common` or `--component knowhere` to run one build. The compiler runs with networking disabled. An 87-byte synthetic prefix preserves the space reserved in the ELF data layout for source path strings. The standard [path transform](../../native_paths.py) removes this prefix without changing offsets. The final files are `outputs/libmilvus-common.so` and `outputs/libknowhere.so`. Pack only those checked outputs with the two other normalized libraries.

## Remaining inputs

The other two libraries are still independent prerequisites for the compact recipe. Core uses the Milvus 3.0.8 C++ sources and the Rust Tantivy binding, with the Lingua data split out. Storage uses the version in `sources.json` with its Rust bridge and GNU gold link step. Their source-only construction and the rebuilding of all transitive dependency packages are outside this script. The four-library archive and the prepared toolchain need independent distribution review.
