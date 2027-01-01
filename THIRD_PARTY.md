# Third-party components

The [project license](LICENSE) covers Milvus Local. Upstream code and libraries retain their own licenses and notices. The table lists selected components.

| Component | Use in Local | Terms and build information |
|---|---|---|
| [Milvus](https://github.com/milvus-io/milvus) | Server compiled from the source pinned in [core.lock](core.lock) | [Upstream license](https://github.com/milvus-io/milvus/blob/5cb562accd9a7228bda1a4310f00171f3aee2547/LICENSE) and [engine changes](engine/README.md) |
| [go-yaml v3.0.1](https://github.com/go-yaml/yaml/tree/v3.0.1) | CLI configuration parsing and editing | [License](third_party/yaml.v3/LICENSE) and [notice](third_party/yaml.v3/NOTICE) |
| [Woodpecker v0.1.50](https://github.com/zilliztech/woodpecker/tree/v0.1.50) | Embedded write-ahead log, including server code. Local changes the [writer](engine/woodpecker.patch), [write scheduling](engine/v2/wal.patch), [codec](engine/v2/wal-buffer.patch) and [storage client](engine/v2/loopidle.patch). | The upstream [directory license map](third_party/woodpecker/LICENSE.txt) offers [AGPLv3 or SSPLv1](third_party/woodpecker/server/LICENSE) for server code. Other directories use [Apache 2.0](third_party/woodpecker/APACHE-LICENSE-2.0.txt) subject to individual file notices. |
| [go-faster/fs v0.15.0](https://github.com/go-faster/fs/tree/v0.15.0) | In-process S3-compatible store | [Storage patch](storage/fs.patch) and the upstream license embedded by [the packager](packaging/bundle.py) |
| GNU C Library loader | A patched loader reads native libraries out of the executable | [Modification notice](native/rtld/NOTICE.md), [license texts](native/rtld/licenses/) and [source and replacement procedure](native/rtld/README.md) |
| [Intel SVS v0.5.1](https://github.com/intel/ScalableVectorSearch/releases/tag/v0.5.1) | Unmodified runtime library supplied by Intel | The [input builder](build/native.sh) retains the original runtime, LICENSE, THIRD-PARTY-PROGRAMS and EVE notice. |
| [Milvus CPU image](build/image-inputs.json) | Native libraries and defaults | Review both shared and statically linked dependencies. The image manifest identifies shared objects but does not enumerate every component linked into them. |

Keep the matching source and any required relinking materials with each build. For native libraries, check both shared and static inputs, including GEOS and GNU libiconv.

Local fetches Lingua language resources on demand. [Milvus Backup](docs/milvus-backup.md) is an independent tool. The acceptance suite uses the official binary as a test dependency. Upstream terms apply when mirroring or bundling these components.
