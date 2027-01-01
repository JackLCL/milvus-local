"""Validate and assemble the ARM64 runtime from individually pinned components."""

import hashlib
import json
import mmap
from pathlib import Path
import struct
import sys

LOCK = json.loads(Path(__file__).with_name("manifest.json").read_text())


def check(data, record):
    if len(data) != record["size"] or hashlib.sha256(data).hexdigest() != record["sha256"]:
        raise ValueError("input differs from " + record["sha256"])


def write(path, data):
    with path.open("xb") as f:
        f.write(data)
    path.chmod(0o700)


def split(source, directory):
    with source.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        check(data, LOCK["executable"])
        directory.mkdir(mode=0o700)
        for start, entry in LOCK["parts"].items():
            component = data[int(start) : int(start) + entry["size"]]
            check(component, entry)
            write(directory / entry["name"], component)


def assemble(directory, target):
    with target.open("xb+") as f:
        for start, entry in LOCK["parts"].items():
            component = (directory / entry["name"]).read_bytes()
            check(component, entry)
            f.write(bytes(-f.tell() % 65536))
            if int(start) != f.tell():
                raise ValueError("wrong offset")
            f.write(component)
        for offset, name in LOCK["links"]:
            size = LOCK["parts"][str(offset)]["size"]
            f.write(struct.pack("<QQ240s", offset, size, name.encode()))
        f.write(struct.pack("<8sII", b"MLVSELF1", len(LOCK["links"]), 256))
        f.flush()
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            check(data, LOCK["executable"])
    target.chmod(0o700)


def seal(directory, target):
    stub = (directory / "static/stub").read_bytes()
    check(stub, LOCK["decoder"])
    payload = (directory / "payload").read_bytes()
    if payload[:32].hex() != LOCK["executable"]["sha256"]:
        raise ValueError("wrong payload")
    package = stub + hashlib.sha256(payload).digest() + payload
    check(package, LOCK["installer"])
    write(target, package)
    direct = (directory / "direct/stub").read_bytes()
    write(target.with_name("milvus-arm64.run"), direct + package[len(stub):])


if __name__ == "__main__":
    action, source, target = sys.argv[1:]
    {"split": split, "assemble": assemble, "seal": seal}[action](Path(source), Path(target))
