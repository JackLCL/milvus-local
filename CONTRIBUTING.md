# Contributing to Milvus Local

Use [Issues](https://github.com/JackLCL/milvus-local/issues) for reproducible problems and proposals. For a bug, include the Local and Milvus Core versions, platform, a minimal reproduction and the expected and actual behavior. Remove credentials, private data and machine-specific paths from logs.

## Development

1. Start a topic branch from `main`. External contributors can work in a fork.
2. Run `make test` for CLI and validation tests. See [BUILD.md](BUILD.md) for the Linux build environment.
3. For changes to the installer or runtime, build in an isolated user directory. Check startup, a write and search, repeated startup and clean shutdown. See the [installer tests](installer/README.md#test-a-generated-installer).
4. Open a pull request against `main`. Describe the user-visible change, tests run and any gaps. Add a regression test for a bug fix where possible.

Keep changes to upstream Milvus in the local build process. Use the [Standalone comparison](experiments/c2_acceptance/README.md) for SDK, storage and migration changes. Keep build outputs, data directories and raw reports out of commits.

## Updating the source preview

The revision in [install.sh](install.sh) selects a tested source commit. Keep that commit reachable from `main`. Verify the command from a clean directory without GitHub credentials when updating the pin. The Local version follows `v<core>-local.<revision>`. Check the [distribution notes](BUILD.md#distribution) before preparing any binary release.
