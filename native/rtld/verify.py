"""Compare the loader to pinned source output and optionally to a Milvus Local bundle."""
# SPDX-License-Identifier: LGPL-2.1-or-later

import argparse
import hashlib
from pathlib import Path
import struct

HERE = Path(__file__).resolve().parent
NAME = b"/@milvus/runtime/ld-linux-x86-64.so.2"


def check(ok, why):
    if not ok:
        raise ValueError(why)


def verify(path, pin, bundle):
    with path.open("rb") as f:
        loader = f.read((1 << 20) + 1)
    check(64 <= len(loader) <= 1 << 20, "Unsupported loader size")
    check(loader[:7] == b"\x7fELF\x02\x01\x01" and
          struct.unpack_from("<HH", loader, 16) == (3, 62), "Unexpected ELF header")
    digest = hashlib.sha256(loader).hexdigest()
    check(digest == pin, "Loader SHA-256 mismatch")
    print("Loader bytes", len(loader), "SHA-256", digest)
    if not bundle:
        return
    with bundle.open("rb") as f:
        check(f.seek(0, 2) > 272, "Bundle is too small")
        footer = f.seek(-16, 2)
        magic, count, stride = struct.unpack("<8sII", f.read(16))
        check(magic == b"MLVSELF1" and 0 < count <= 512 and stride == 256,
              "Unexpected Milvus Local directory")
        table = footer - count * stride
        check(table > 0, "Truncated directory")
        f.seek(table)
        pos, size, name = struct.unpack("<QQ240s", f.read(256))
        check(name.split(b"\0", 1)[0] == NAME and size == len(loader)
              and 0 < pos <= table - size and pos % 4096 == 0,
              "Invalid loader directory entry")
        f.seek(pos)
        check(f.read(size) == loader, "Bundled loader differs from supplied loader")
        f.seek(0)
        # The Go linker writes main.loaderSHA as the hexadecimal string.
        check(digest.encode() in f.read(min(pos, 64 << 20)), "No loader digest in CLI")
    print("Bundled loader is byte-identical and its digest is present in the CLI")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("loader", type=Path)
    parser.add_argument("--bundle", type=Path, help="Expanded milvus executable")
    parser.add_argument("--sha256", default=(HERE / "LOADER.sha256").read_text().split()[0],
                        help="Digest of an explicitly selected custom build")
    args = parser.parse_args()
    verify(args.loader, args.sha256, args.bundle)
