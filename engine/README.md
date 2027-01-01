# How Milvus Local runs the native engine

The Local launcher starts the Milvus 3.0.8 server, embedded etcd, a Woodpecker write-ahead log and an S3-compatible object store in one process. For the prebuilt Linux packages, follow the [quickstart](../README.md#install-and-start). The commands below are for contributors building on Linux x86-64.

## Build the engine

After preparing the [build environment](../BUILD.md), run `make engine` from the repository root. It writes `.cache/engine-v2/milvus`. Run `make build` for the complete self-extracting package.

[build.sh](build.sh) compiles the Go server from the revision in [core.lock](../core.lock). The default [native input script](../build/native.sh) extracts libraries and configuration from the pinned Milvus CPU image, fetches Intel SVS from its upstream release and builds the [modified loader](../native/rtld/README.md) unless a matching one is supplied. The build verifies the input digests and applies [Go symbol sharing](../native/goelf/README.md) after linking. The public binaries use separate [compact x86-64](../build/compact/README.md) and [ARM64](../build/arm64/README.md) recipes.

## How Local integrates with upstream Milvus

- Each build starts with a fresh source tree under `.cache/engine-v2/core` and disables the parent Go workspace. The build adds entry points and patches dependencies in this private copy.
- [early.go.in](early.go.in) checks launch arguments and environment variables before Milvus packages initialize. [main.go.in](main.go.in) starts object storage, calls `milvus.Main` and closes storage once Milvus returns during a normal shutdown.
- [overlay.py](overlay.py) uses the Go compiler's `-overlay` option to restrict listeners to loopback and keep PID and session files in the instance's private runtime directory. The build fails if the expected replacement counts change.
- [woodpecker.py](woodpecker.py) checks the Woodpecker v0.1.50 version and module digest, creates a private dependency copy, applies the [WAL writer patch](woodpecker.patch) and adds [regression tests](idle_test.go.in). [v2/prepare.py](v2/prepare.py) applies further worker, WAL and runtime changes. The Go module cache stays intact. Review idle detection, error notifications and write acknowledgements when upgrading dependencies.
- [module.patch](module.patch) and [extra.sum](extra.sum) describe the combined dependency graph. Adding object storage can raise the versions selected by Go. The `replace` directives preserve upstream versions of shared dependencies, including bbolt for etcd and Prometheus libraries for the metrics endpoint.

## Verify a change

After editing engine code, patches or tests, run `make engine` again to regenerate the source tree. From the repository root, run the storage tests.

```bash
(
  cd .cache/engine-v2/core
  GOWORK=off GOTOOLCHAIN=go1.26.12 go test -mod=readonly \
    -tags dynamic,test -gcflags='all=-N -l' -count=1 \
    github.com/milvus-io/milvus/cmd/local/storage
)
```

When upgrading Milvus, review the commit, image digest, header checksums, dependency graph and overlays together. Inspect the final module versions and replacements with `go version -m .cache/engine-v2/milvus`. After packaging, repeat the [lifecycle, SDK and migration checks](../experiments/c2_acceptance/README.md). Confirm that `/metrics` returns HTTP 200 and every listener binds only to loopback.
