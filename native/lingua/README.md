# On-demand language identification

Milvus Local fetches the Lingua model when an analyzer first requests it. Ordinary vector search and the default Whatlang identifier run without this model. The details below apply to the Linux x86-64 package with 4 KiB pages and the pinned Milvus 3.0.8 CPU libraries. For ARM64, see the [release instructions for language resources and dictionaries](../../release/README.md#optional-features).

## Use a local model or mirror

For an offline x86-64 instance, place the verified `lingua-3.0.8-amd64.bin` beside the installed `milvus` executable or set an explicit URL before starting the server. For example, if the model is in `/mnt/mirror`, start a stopped instance with the following command.

```bash
MILVUS_LOCAL_LINGUA_URL=file:///mnt/mirror/lingua-3.0.8-amd64.bin ~/.local/bin/milvus
```

A running server reads its configuration at startup. Restart it to apply changes. The x86-64 installer uses `--source` to find the package. To switch model mirrors, set `MILVUS_LOCAL_LINGUA_URL`.

Local checks its cache first. The default path is `~/.milvus/models/lingua-3.0.8-amd64.bin`. Setting `MILVUS_LOCAL_HOME` changes the instance directory that contains `models/`. A verified cache works even if the original source is unavailable. When the file is absent or corrupt, the portable x86-64 runtime selects a source in this order.

1. An explicit `MILVUS_LOCAL_LINGUA_URL`. Supported locations are HTTPS, loopback HTTP and absolute `file:///` URLs.
2. The model beside the executable.
3. Pinned language resources from `static.crates.io`. The runtime verifies each archive and the reconstructed model against the [resource manifest](assets.go).

A failed explicit source returns an error. Local keeps the requested identifier and does not silently switch to another one. Database backups exclude the model cache. Provision the resource on the destination before migrating an offline collection that uses Lingua.

## How the model loads

- [split.py](split.py) checks the input library's SHA-256 and ELF layout, then separates whole read-only model pages. Mixed and partial pages stay with the library. The script splits the read-only segment around a zero-filled reservation, reuses a `PT_NOTE` program header and preserves the original note sections. Virtual addresses, slice references, instructions and unwind tables stay intact. The build verifies the model digest and reconstructs the full original read-only segment for comparison. A new version, architecture or layout requires a fresh review.
- [stage.sh](stage.sh) adds the hooks to the isolated engine source tree. [hook.cc.in](hook.cc.in) uses the existing C ABI to intercept tokenizer creation, validation and registration, full-text writer creation and phrase-match distance calculation. [model.go](model.go) recognizes string and object forms of Lingua, including nested analyzers.
- The runtime serializes initialization in each process, limits download size and checks exact lengths and SHA-256 values. It writes a private temporary file, syncs it, renames it atomically and syncs the directory. It then reopens the file read-only, verifies it again, checks the native reservation and its permissions, and maps the same descriptor privately at the original addresses.
- Cached files persist after shutdown. Never truncate a file that a running process may still have mapped.

## Verify the build

Follow the [build guide](../../BUILD.md), run `make setup` to prepare the test model and SDKs, then run `make accept`. Inspect the `lingua_cold_start_and_cache` result. The build extracts the test model separately from the pinned upstream image and excludes it from the runtime package size.
