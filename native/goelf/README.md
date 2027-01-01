# Sharing Go symbol names in the Local executable

The Linux x86-64 [engine build](../../engine/build.sh) runs [fold.py](fold.py) after linking and stripping the server. This step reduces the installed file size by sharing copies of symbol names. It targets the exact ELF layout pinned by Milvus Local. The build records its results in `.cache/engine-v2/fold.json`.

Go stores function names in its program counter table. Plugin-enabled ELF files also need a dynamic string table. The script puts strings unique to the dynamic table in a prefix and maps existing read-only name pages at a second virtual address. Both tables then refer to a single copy of the shared bytes on disk.

The transformation preserves dynamic names, symbol order, hash chains, addresses and traceback data. Removing symbols or changing compiler settings for exported packages can break plugin loading.

## Debug a folded engine

ELF sections cannot directly overlap. The original `.gopclntab` section information is stored in `.mlvspc`, and the Go runtime still reads the original addresses. For offline tools that expect conventional section headers, create a diagnostic copy from the matching engine or single-file executable.

From the repository root, choose a new output file and run the following commands.

```bash
mkdir -p .cache/diagnostics
python3 -B native/goelf/fold.py debug .cache/engine-v2/milvus .cache/diagnostics/engine.debug
readelf -SW .cache/diagnostics/engine.debug | grep gopclntab
```

Use the diagnostic copy only for address resolution. Do not run it as the server or further strip, relink or rearrange the folded executable. Revalidate page mappings, table entries and plugin loading whenever Go, the linker, the architecture or the upstream version changes. Keep the script's layout checks enabled.
