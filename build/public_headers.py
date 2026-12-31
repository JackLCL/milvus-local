"""Recreate Milvus Local's Linux amd64 cgo headers and musl-dev from public inputs.

Run after creating .cache/kit and before compiling the Milvus engine. Supply
--sources DIR to retain the four verified archives, or use --offline with a
populated source directory. No sudo or prebuilt Milvus checkout is needed.
"""

import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile

# Milvus core.lock 5cb562a: internal/core/thirdparty/{milvus-common,milvus-storage}
# and internal/core/conanfile.py. Check these pins whenever the core changes.
COMMON = "5555ae1e9675249963c5ffa27d65e8d0f2de3739"
STORAGE = "2b00448b15b950b36cc9589c4d3a25d78e35fc1f"
SOURCES = (
    ("common", "zilliztech/milvus-common", COMMON,
     "45843096fdeaca75b34b7429b8c577c6d5ee0e1df400a0866b0e09ed6626c34d",
     "milvus-common-" + COMMON + "/include/", ("common/common_type_c.h",)),
    ("storage", "milvus-io/milvus-storage", STORAGE,
     "6a1fbc7be52a2701593f60abfc76b05d51f6af1aca9dd09d289c3dbe3ffe21ef",
     "milvus-storage-" + STORAGE + "/cpp/include/", ()),
    ("rdkafka", "confluentinc/librdkafka", "refs/tags/v2.6.1",
     "0ddf205ad8d36af0bc72a2fec20639ea02e1d583e353163bf7f4683d949e901b",
     "librdkafka-2.6.1/src/", ("rdkafka.h", "rdkafka_mock.h")),
    ("rocksdb", "facebook/rocksdb", "refs/tags/v6.29.5",
     "ddbf84791f0980c0bbce3902feb93a2c7006f6f53bfd798926143e31d4d756f0",
     "rocksdb-6.29.5/include/", ("rocksdb/c.h",)),
)
MUSL_URL = "https://archive.ubuntu.com/ubuntu/pool/universe/m/musl/musl-dev_1.1.24-1_amd64.deb"
MUSL_SHA = "6281158a1c0ea3c3e3f540f8c09cf00b4d114e4d55ecb4ed420ff5fe1a578250"
TREE_SHA = "ba598a2730c2dcb369efdf3340d790f35fe7b9bab7866c9b46d29a397d21025b"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch(path, url, expected, offline):
    if path.is_symlink():
        raise ValueError("Refusing a symlink for " + path.name)
    if not path.exists():
        if offline:
            raise FileNotFoundError("Missing offline input " + path.name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as stage:
            temp = Path(stage) / "download"
            subprocess.run(["curl", "-qfsSL", "--proto", "=https", "--proto-redir",
                            "=https", "--retry", "3", "--max-time", "300",
                            "-o", str(temp), url], check=True)
            if digest(temp) != expected:
                raise ValueError("Downloaded SHA-256 mismatch for " + path.name)
            os.link(temp, path)
    if not path.is_file() or digest(path) != expected:
        raise ValueError("Cached SHA-256 mismatch for " + path.name)
    print("SHA-256 OK", path.name, flush=True)


def check_headers(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a plain headers directory")
    lines = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Unexpected entry in include tree")
        if path.is_file():
            lines.append(digest(path) + "  " + path.relative_to(root).as_posix() + "\n")
    if len(lines) != 130 or hashlib.sha256("".join(lines).encode()).hexdigest() != TREE_SHA:
        raise ValueError("Unexpected include tree. Refusing to overwrite existing headers")
    print("130 headers verified", TREE_SHA, flush=True)


def populate(root, sources, offline):
    for key, project, rev, pin, prefix, wanted in SOURCES:
        src = sources / (key + ".tar.gz")
        fetch(src, "https://codeload.github.com/" + project + "/tar.gz/" + rev, pin, offline)
        with tarfile.open(src, mode="r|gz") as archive:
            for member in archive:
                if not member.isfile() or not member.name.startswith(prefix):
                    continue
                name = member.name[len(prefix):]
                if wanted and name not in wanted:
                    continue
                if not wanted and not name.startswith("milvus-storage/"):
                    continue
                if any(part in ("", ".", "..") for part in name.split("/")):
                    raise ValueError("Unsafe source member")
                target = root / ("librdkafka" if key == "rdkafka" else "") / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as out:
                    out.write(archive.extractfile(member).read())
    check_headers(root)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--headers", type=Path, default=Path(".cache/kit/headers"))
    parser.add_argument("--download", type=Path, default=Path(".cache/download"))
    parser.add_argument("--sources", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    fetch(args.download / "musl-dev.deb", MUSL_URL, MUSL_SHA, args.offline)
    if args.headers.exists() or args.headers.is_symlink():
        check_headers(args.headers)
        return
    args.headers.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.headers.parent) as stage:
        root = Path(stage) / "headers"
        populate(root, args.sources or Path(stage), args.offline)
        root.rename(args.headers)


if __name__ == "__main__":
    main()
