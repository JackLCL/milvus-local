# Replacing GEOS and GNU libiconv on Linux x86-64

This optional kit is specific to Milvus Local 3.0.8-local.2. Use it to relink Core and Storage with your own compatible static libraries and produce a separate executable. Stop the installed instance before making a copy of any data for testing. The steps below write to a fresh working directory. The smoke test creates its own temporary home and uses a loopback port.

Verify the release checksums before extracting anything. Use a private directory with at least 12 GiB free on an executable filesystem. You need Bash, GNU tar, zstd, Python 3.11+, curl, Bubblewrap with user namespaces, micromamba, GNU binutils, patch, make, CMake 3.31 and Ninja. The link was tested with the Ubuntu 20.04 amd64 userspace, 4 KiB pages and binutils 2.34. Use that userspace directly or set RELINK_SYSROOT to an equivalent merged-usr root with Python and strip. Linking runs without network access. Running the resulting database requires executable memfd support.

## Restore and relink

Let ASSETS point to a verified release directory and BASE to the unmodified, expanded executable (normally ~/.local/bin/milvus). MODEL is the absolute path to lingua-3.0.8-amd64.bin from the stock build's .cache/download directory. Running the repository's build/native.sh generates this file from the pinned CPU image. An existing verified model cache also works.

```bash
set -euo pipefail
umask 077
name=milvus-local-v3.0.8-local.2-linux-amd64
tar --zstd -xf "$ASSETS/$name-relink.tar.zst"
tar -xzf "$ASSETS/$name-sources.tar.gz"
tool=$PWD/compiler
python3 -IBS relink/scripts/toolchain.py "$PWD/packages"
MAMBA_ROOT_PREFIX="$PWD/mamba" micromamba create --offline --no-rc -y \
  -p "$tool" -f "$PWD/packages/explicit.txt"
bash relink/scripts/relink.sh relink/inputs "$BASE" "$MODEL" "$tool" baseline
bash relink/scripts/smoke.sh baseline
```

The toolchain script downloads and verifies the 19 listed conda-forge packages. It also works offline when packages are already cached at the listed paths. The kit omits the compiler, unneeded archives, 53 shared dependencies and 74 model ranges. The preparation script restores those ranges from MODEL and copies the shared libraries from BASE. It verifies the complete set of 500 original link inputs before starting the linker. Use a different output directory for each run. Avoid sharing a writable inputs directory between concurrent runs.

## Use modified libraries

The following optional test compiles GEOS 3.12.0 and libiconv 1.17 with two extra symbols. Omit MARK_TEST_LIBRARIES for ordinary builds. To use your changes, build position-independent archives matching the same ABI and supply a directory containing libgeos.a, libgeos_c.a and libiconv.a in place of replacements/changed. The original archives stay intact.

```bash
MARK_TEST_LIBRARIES=1 bash relink/scripts/build-replacements.sh sources "$tool" replacements
bash relink/scripts/relink.sh relink/inputs "$BASE" "$MODEL" "$tool" modified replacements/changed
nm -D modified/libmilvus*.so | grep -E ' T ML_(GEOS|ICONV)_relink_test$'
bash relink/scripts/smoke.sh modified
```

Use modified/milvus as a separate development build. The program contains the original Go components and the two newly linked shared objects. The loader uses a fixed model address range. Incompatible ELF layouts are rejected. Reassembled executables have different checksums and do not carry the official release signature. Keep the corresponding source, changes and notices with any subsequent distribution.
