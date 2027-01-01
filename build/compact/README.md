# Rebuild Milvus Local v3.0.8-local.3 for Linux amd64

Run this recipe in a clean [v3.0.8-local.3 checkout](https://github.com/JackLCL/milvus-local/tree/v3.0.8-local.3). The source lock pins that release, including its CLI.

The default source profile still uses the official CPU image. This optional recipe targets the **89,793,728-byte** download. It recompiles the Go server, CLI, loader stub and compression streams. It takes four specific prebuilt shared libraries as a separate build input. No database executable, Git checkout or source cache belongs in that input.

To also produce `out/milvus-amd64.run`, run this recipe from the [manual installer revision](https://github.com/JackLCL/milvus-local/tree/v3.0.8-local.3.linux.1) with the same inputs. The build keeps the original `out/milvus.run` for the curl installer and adds a self-installing launcher over the same compressed payload.

## Prepare the inputs

Use a trusted checkout containing this recipe and the source files pinned in [SOURCE.sha256](SOURCE.sha256). The base revision is [0b8a07b](https://github.com/JackLCL/milvus-local/tree/0b8a07b75dc6a9dd2f1285b71f9ee539867418ff). In a separate checkout of that revision run `bash build/native.sh` with the [documented toolchain](../../BUILD.md). Keep these three files from its `.cache/download` directory.

- `native-linux-amd64-v3.0.8.tar.gz`, the standard image kit with digest starting `2faf2bef`
- `5cb562accd9a7228bda1a4310f00171f3aee2547.tar.gz`, upstream Milvus
- `musl-dev.deb`, static decoder headers and libraries

Supply `milvus-local-native-overlay-v3.0.8-local.3-linux-amd64.tar.gz` from the [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3). Check [lock.json](lock.json) against trusted release metadata. It pins the archive, its members, the three standard inputs, the prepared kit and the final outputs. The archive contains exactly four regular files with uid and gid 0 and no path prefixes.

| Library | Bytes |
|---|---:|
| libknowhere.so | 28,722,280 |
| libmilvus-common.so | 19,764,136 |
| libmilvus-storage.so | 130,962,488 |
| libmilvus_core.so | 64,640,408 |

The [native replay](native/README.md) also supports rebuilding Common and Knowhere from upstream source archives with a prepared compiler and pinned dependencies. It checks the normalized outputs against the same lock. Core and Storage must be supplied separately.

When preparing the overlay from these exact path-normalized files, put them in a separate directory and run the following from the project root. The output file must be new. Both commands fail on a checksum mismatch.

```bash
overlay="$PWD/milvus-local-native-overlay-v3.0.8-local.3-linux-amd64.tar.gz"
python3 -IBS build/compact/compact.py pack /path/to/four-libraries "$overlay"
python3 -IBS build/compact/compact.py verify "$overlay"
```

## Offline build and CI

Start in a clean checkout without `.cache` or `out`. Use Ubuntu 20.04 amd64, GCC 9.4, GNU binutils 2.34, GNU tar 1.30, gzip 1.10, Go 1.26.12, Python 3.11 and uv. A different archiver may produce a different digest even when the extracted files match. Prepare a local Go module proxy containing all locked modules, including the requested toolchain if needed, and a local wheel directory containing NumPy 2.4.6. Install Python 3.11 before going offline. The commands below use local resources only.

```bash
export GOPROXY=file:///path/to/go-proxy
export UV_NO_INDEX=1 UV_FIND_LINKS=/path/to/wheels
export JOBS=6 WORKERS=3
python3 -IBS build/compact/test_profile.py
bash build/compact/ci.sh /path/to/standard/download "$overlay"
python3 -IBS build/compact/verify.py
```

The CI command verifies the build sources and 89 native objects, replaces four, and preserves the other 85 plus the image notices and headers. The regular dependency checks verify the resulting digest and 130 headers before compilation. Absolute build directories can affect Go and GNU build identifiers. The temporary engine script supplies the two frozen identifiers to the linker. The checkout remains unchanged. Both identifiers are public build metadata. Acceptance requires matching the full SHA-256 of each output.

| Output | SHA-256 |
|---|---|
| Compact native kit | `4ca98bebe086fe2f8e10121381a69f7cd28e2b5f6449d032b9ecb1cac431553d` |
| Go server | `82b7f33c345c47a6e791f01dac73beea3127d8ee9cf03b2b8b5555feb91c598a` |
| `out/milvus` | `86ec6118ce29cfc0bbc73f647c2b9c37027f3ae2054733091d47792a35da5952` |
| `out/milvus.run` | `7311209ba70d33c893aea844bea4f0e41526ee50953df364ca2ed341f42b063d` |

The installer in `out` uses the neighboring package. Verification also renders the release URL variant in memory and checks its digest. Nothing is installed or published. Optional language resources and backup tools are separate. Preserve the applicable [third-party terms](../../THIRD_PARTY.md) when reviewing distribution. This recipe establishes reproducibility from pinned build inputs. A source-only rebuild of every native dependency remains outside its scope.
