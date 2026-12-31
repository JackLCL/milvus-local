# Third-party components

The [project license](LICENSE) does not replace the licenses that accompany upstream code, external libraries or generated binaries. These notes identify components that need separate review. They are not a complete inventory of an installed program or authorization to redistribute one.

| Component | Use in Local | Terms and build information |
|---|---|---|
| [Milvus](https://github.com/milvus-io/milvus) | Server compiled from the source pinned in [core.lock](core.lock) | [Upstream license](https://github.com/milvus-io/milvus/blob/5cb562accd9a7228bda1a4310f00171f3aee2547/LICENSE) and [engine changes](engine/README.md) |
| [Woodpecker v0.1.50](https://github.com/zilliztech/woodpecker/tree/v0.1.50) | Embedded write-ahead log, including server code. The [writer patch](engine/woodpecker.patch) changes idle synchronization in [writer_impl.go](https://github.com/zilliztech/woodpecker/blob/v0.1.50/server/storage/objectstorage/writer_impl.go). | The upstream [directory license map](third_party/woodpecker/LICENSE.txt) offers [AGPLv3 or SSPLv1](third_party/woodpecker/server/LICENSE) for server code. Other directories use [Apache 2.0](third_party/woodpecker/APACHE-LICENSE-2.0.txt) subject to individual file notices. |
| [go-faster/fs v0.15.0](https://github.com/go-faster/fs/tree/v0.15.0) | In-process S3-compatible store | [Storage patch](storage/fs.patch) and the upstream license embedded by [the packager](packaging/bundle.py) |
| GNU C Library loader | A patched loader reads native libraries out of the executable | [Modification notice](native/rtld/NOTICE.md), [license texts](native/rtld/licenses/) and [source and replacement procedure](native/rtld/README.md) |
| [Intel SVS v0.5.1](https://github.com/intel/ScalableVectorSearch/releases/tag/v0.5.1) | Unmodified runtime library supplied by Intel | The [input builder](build/native.sh) retains the original runtime, LICENSE, THIRD-PARTY-PROGRAMS and EVE notice. |
| [Milvus CPU image](build/image-inputs.json) | Native libraries and defaults | Review both shared and statically linked dependencies. The image manifest identifies shared objects but does not enumerate every component linked into them. |

The binary distribution review must cover the complete artifact, including the installer, the applicable terms for Woodpecker server code, required corresponding sources and the ability to replace or relink applicable libraries. In particular, check GEOS and GNU libiconv in the native link inputs. Keep notices and the matching source kit alongside each build under review. Do not use this source tree alone as a substitute for those materials.

Milvus Backup and the Lingua language resources are fetched separately. Their upstream terms also apply when those resources are mirrored or bundled.
