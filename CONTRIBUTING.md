# Contributing to Milvus Local

Use [Issues](https://github.com/JackLCL/milvus-local/issues) for reproducible problems and proposals. For a bug, include the Local and Milvus Core versions, platform, a minimal reproduction and the expected and actual behavior. Remove credentials, private data and machine-specific paths from logs.

## Development

1. Start a topic branch from `main`. External contributors can work in a fork.
2. Run `make test` for CLI and validation tests. See [BUILD.md](BUILD.md) for the Linux build environment.
3. For changes to the installer or runtime, build in an isolated user directory. Check startup, a write and search, repeated startup and clean shutdown. See the [installer tests](installer/README.md#test-a-generated-installer).
4. Open a pull request against `main`. Describe the user-visible change, tests run and any gaps. Add a regression test for a bug fix where possible.

Keep changes to upstream Milvus in the local build process. Use the [Standalone comparison](experiments/c2_acceptance/README.md) for SDK, storage and migration changes. Keep build outputs, data directories and raw reports out of commits.

## Updating the quickstart

The [Linux launcher](install-linux.sh) selects a versioned installer for each supported CPU. Check the pinned digests against the approved release files. Run `python3 -IBS installer/test_linux.py` and test both [`milvus status`](README.md#cli-reference) and the [curl example](README.md#try-a-vector-search) from a clean home. Keep all user-facing examples, output and demos in English. Preserve language-specific test data for Unicode interoperability and tokenizer checks.

## Updating the source installer

The revision in [install.sh](install.sh) selects a tested source commit. Keep that commit reachable from `main`. Verify the command from a clean directory without GitHub credentials when updating the pin. The Local version follows `v<core>-local.<revision>`. Check the [distribution notes](BUILD.md#distribution) before preparing any binary release.

## Artwork

The README, demo and [social preview](docs/social-preview.png) use the [Milvus color icon](https://github.com/milvus-io/artwork/blob/e8e38c06760d1d6f066b426bf2d8dc667fbb0f23/icon/color/milvus-icon-color.svg) from [milvus-io/artwork](https://github.com/milvus-io/artwork). Preserve the original proportions and colors. See the [upstream usage guidelines](https://github.com/milvus-io/artwork/blob/e8e38c06760d1d6f066b426bf2d8dc667fbb0f23/LICENSE.md).
