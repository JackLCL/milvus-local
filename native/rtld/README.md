# Milvus Local loader source

This loader is the modified GNU C Library dynamic linker inside Milvus Local
for Linux x86-64, 4 KiB pages. The installed Milvus file also
contains a Go launcher, server and native shared libraries. The launcher
pins the loader's SHA-256 at build time. It runs a sealed copy of the loader
and supplies the bundled file on descriptor 4. No system installation,
privilege escalation, change to the host linker or separate storage service
is needed to build or inspect this loader.

## Source and notices

- [Ubuntu glibc 2.35-0ubuntu3.19](https://launchpad.net/ubuntu/+source/glibc/2.35-0ubuntu3.19)
  is the exact source package. The source distribution includes the signed
  .dsc, GNU tarball, detached signature and Ubuntu packaging archive under
  `sources/`. A source checkout without these files can fetch the same
  inputs with `bash fetch.sh sources`. The upstream signed archive and the
  Ubuntu patch archive are preserved byte for byte.
- See [the change notice](NOTICE.md), [GNU LGPL 2.1](licenses/COPYING.LIB),
  [GNU GPL 2](licenses/COPYING), [component terms](licenses/LICENSES) and
  [the original Debian packaging notice](licenses/debian-copyright). The
  versions in the pinned source package govern this build.
- `SOURCES.sha256` pins the archives, local patches and license copies.
  `LOADER.sha256` pins the tested output. Authenticate this source package
  independently before trusting any checksums it contains.
- `verify-signatures.sh` optionally checks the uploader signature against the
  recorded Ubuntu uploader fingerprint and the tarball signature against
  Debian's packaged upstream key. It downloads the public uploader key from
  Ubuntu by default. For offline checks, set `UBUNTU_UPLOADER_KEY` to the
  absolute path of an armored key. The packaged GNU signing key is expired.
  The historical signature verified, with an expiration warning. Key trust
  and distribution permission require separate review.

## Rebuild and compare

Run the following from this directory. Use a fresh output directory.
The reference toolchain was Ubuntu 20.04 amd64, GCC/G++ 9.4.0, binutils
2.34, GNU make 4.2.1, Linux headers 5.4.0, dpkg-dev, Perl, patch, m4, gawk,
bison, tar and xz-utils. Python 3 runs the checks. curl is used only for
downloads. Confirm that /bin/sh and the compiler toolchain work in the
build environment. Different compilers can change the output bytes.

```bash
[ -d sources ] || bash fetch.sh sources
sha256sum -c SOURCES.sha256
bash verify-signatures.sh
bash fetch.sh --tools build-tools
RTLD_TOOLS="$PWD/build-tools" JOBS=8 bash build.sh result
python3 -BS verify.py result/milvus-rtld
```

The optional tool download pins Ubuntu's bison 3.5.1 and gawk 5.0.1
packages. Both are unpacked inside the build workspace. With those tools
already installed, omit the tool download and RTLD_TOOLS. Keep m4 and the
shared libraries needed by these tools available, including libsigsegv.
For offline builds, use the source archive with available local build tools,
or set RTLD_SOURCES to an absolute path containing all four source files.

The script verifies pinned source hashes before extraction. It uses
`dpkg-source --no-check` because the uploader key is often absent on build
hosts. The signature checks above are separate. dpkg-source applies the
Ubuntu packaging patches. The script then applies rtld.patch with no fuzz,
adds dl-local.h to elf/, configures glibc outside the source tree, runs
`make lib`, and strips only the resulting elf/ld.so for delivery. Build logs
remain under the output directory. No compiled binary is distributed here.

To compare the selected loader against an expanded Milvus executable, run
`python3 -BS verify.py result/milvus-rtld --bundle /path/to/milvus`.
The check validates the ELF type and architecture, extracts the loader
location from the bundled directory, compares every byte and looks for the
expected digest in the CLI. It never starts the server.

## Relink a personal build

To modify the loader, keep the originals and alter a copy of rtld.patch or
dl-local.h. Run `bash build.sh --custom custom-result` in that copy. This
still verifies the Ubuntu sources and records the modified patch hashes.
Review the resulting `loader.sha256` and the changes before running
or distributing the loader. Test the new loader with its matching libc.

Use a fresh Milvus Local source checkout with the required native build
inputs. The source tree includes the build-time selection helper.

```bash
export MILVUS_LOCAL_RTLD="$PWD/native/rtld/custom-result/milvus-rtld"
export MILVUS_LOCAL_RTLD_SHA256=$(cut -d' ' -f1 native/rtld/custom-result/loader.sha256)
make build
python3 -BS native/rtld/verify.py "$MILVUS_LOCAL_RTLD" \
    --sha256 "$MILVUS_LOCAL_RTLD_SHA256" --bundle out/milvus
```

The packager takes a single in-memory copy of the selected loader, writes it
at the loader slot and embeds its new digest in the compiled launcher.
Both variables must be supplied together. Clear both to return to the
pinned original loader. The replacement affects only the build. No runtime
override, digest bypass or in-place modification of the kit is needed.
For layout changes that exceed the installer's supported size or transform
limits, build the expanded file with `make engine` followed by
`python3.11 -B packaging/bundle.py`. Use a new checkout so stale release
metadata cannot be mistaken for the new build. Review all native dependencies
and their separate terms before distribution.
