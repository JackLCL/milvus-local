"""Restore the shared libraries and language model from verified user inputs."""
import argparse
import hashlib
import json
import mmap
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = "6627a41b4b9a72dbd95f5603a71844a0a9b96d06d1fac2819aae99d2e154d2c0"
MODEL = "528281446dd2eda498bde3448b7c0a6badf05551e1b8cdb23625d40733c76ef3"
TANTIVY = "objects/261/libtantivy_binding.a"


def check(data, digest, name):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"wrong digest for {name}")


def restore(root, name, data, hashes):
    target = root / name
    if target.resolve() != target or not target.is_relative_to(root):
        raise ValueError(f"unexpected path {name}")
    check(data, hashes[name], name)
    if target.exists():
        check(target.read_bytes(), hashes[name], name)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        out.write(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("milvus", type=Path)
    parser.add_argument("model", type=Path)
    args = parser.parse_args()
    root = args.inputs.resolve(strict=True)
    hashes = {}
    for line in (HERE / "input-files.sha256").read_text().splitlines():
        digest, name = line.split("  ")
        hashes[name] = digest
    files = json.loads((HERE / "link-deps.json").read_text())
    layout = json.loads((HERE / "lingua.json").read_text())
    model = args.model.read_bytes()
    check(model, MODEL, "Lingua")
    template = bytearray((root / (TANTIVY + ".template")).read_bytes())
    check(template, layout["sha256"], "object template")
    pos = 0
    for offset, length in layout["slices"]:
        if any(template[offset:offset + length]):
            raise ValueError("unexpected data in template")
        template[offset:offset + length] = model[pos:pos + length]
        pos += length
    if pos != len(model):
        raise ValueError("incomplete model")
    with args.milvus.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        check(data, BASE, "expanded Milvus Local")
        for name, (start, size, digest) in files.items():
            if not name.startswith("deps/") or hashes[name] != digest:
                raise ValueError(name)
            restore(root, name, data[start:start + size], hashes)
        restore(root, TANTIVY, template, hashes)
    print(f"Restored {len(files)} shared dependencies and {len(layout['slices'])} model slices")


if __name__ == "__main__":
    main()
