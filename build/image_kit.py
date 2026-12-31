#!/usr/bin/env python3
"""Build files/ and runtime.json from the pinned Milvus linux/amd64 image.

Requires Python 3.9+, Docker, GNU strip and readelf (tested with Binutils 2.34).
The pinned image must be present locally. The stopped container is never run.
The external loader and SVS library are verified and copied unmodified.
Source path cleanup on the other libraries is a binary transform. Rebuilding
their sources, collecting headers and meeting license obligations are separate
steps. No application executable is included in these runtime inputs.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from native_paths import (
    PRIVATE,
    VENDOR,
    compare_abi,
    require,
    sha,
    transform,
    validate_meta,
)

HERE = Path(__file__).resolve().parent


def read_recipe():
    doc = json.loads((HERE / "image-inputs.json").read_text())
    members = doc["members"]
    require(len(members) == 90 and set(doc["aliases"].values()) == set(range(90)), "invalid alias table")
    require(
        all(name.startswith("/@milvus/") and ".." not in Path(name).parts for name in doc["aliases"]),
        "unexpected virtual path",
    )
    require(
        sorted(m["kind"] for m in members if "source" not in m) == ["engine", "loader", "svs"],
        "missing external input",
    )
    require(len({m["source"] for m in members if "source" in m}) == 87, "invalid image inventory")
    require(re.fullmatch(r"milvusdb/milvus@sha256:[0-9a-f]{64}", doc["image"]), "image digest required")
    return doc


def export_members(cid, expected, raw):
    """Stream the allowlist to numbered files. Never use archive paths as output names."""
    seen = set()
    with subprocess.Popen(["docker", "export", cid], stdout=subprocess.PIPE) as process:
        with tarfile.open(fileobj=process.stdout, mode="r|", bufsize=1 << 20) as archive:
            for member in archive:
                if member.name not in expected:
                    continue
                index, spec = expected[member.name]
                require(
                    member.name not in seen and member.isfile() and member.size == spec["bytes"],
                    "duplicate or unexpected member: " + member.name,
                )
                with archive.extractfile(member) as reader, (raw / str(index)).open("xb") as writer:
                    shutil.copyfileobj(reader, writer, 1 << 20)
                seen.add(member.name)
        while process.stdout.read(1 << 20):
            pass
        require(process.wait() == 0, "docker export failed")
    require(seen == set(expected), "missing image files: " + str(sorted(set(expected) - seen)))


def extract(doc, raw):
    image = doc["image"]
    (inspected,) = json.loads(subprocess.check_output(["docker", "image", "inspect", image]))
    require(
        inspected["Id"] == doc["config"]
        and inspected["Os"] == "linux"
        and inspected["Architecture"] == "amd64",
        "unexpected image configuration",
    )
    cid = subprocess.check_output(
        [
            "docker",
            "create",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--entrypoint",
            "/bin/true",
            image,
        ],
        text=True,
    ).strip()
    require(re.fullmatch("[0-9a-f]{64}", cid), "invalid container identifier")
    try:
        expected = {m["source"]: (i, m) for i, m in enumerate(doc["members"]) if "source" in m}
        export_members(cid, expected, raw)
    finally:
        subprocess.run(["docker", "rm", "-v", cid], stdout=subprocess.DEVNULL, check=True)


def prepare(i, spec, doc, args, work):
    kind = spec["kind"]
    if kind in ("svs", "loader"):
        return getattr(args, kind)
    src = work / str(i)
    require(sha(src.read_bytes()) == spec["input_sha256"], "input mismatch: " + spec["source"])
    if kind == "copy":
        return src
    require(kind in ("strip", "split"), "unknown library preparation")
    obj = work / f"{i}.stripped"
    subprocess.run(["strip", "--strip-unneeded", "-o", str(obj), str(src)], check=True)
    if kind == "strip":
        return obj
    require(sha(args.split.read_bytes()) == doc["split_sha256"], "unexpected Lingua split script")
    dest = work / "split"
    subprocess.run([sys.executable, "-BS", str(args.split), str(obj), str(dest)], check=True)
    require(
        sha((dest / "lingua-3.0.8-amd64.bin").read_bytes()) == doc["model_sha256"],
        "unexpected Lingua data",
    )
    shutil.copyfile(dest / "lingua-3.0.8-amd64.bin", work / "lingua.bin")
    return dest / "libmilvus_core.so"


def install(src, spec, aliases, files):
    blob = src.read_bytes()
    name = aliases[0]
    require(
        sha(blob) == spec.get("prepared_sha256", spec["sha256"]), "prepared digest mismatch: " + name
    )
    data, prefixes, tags = transform(blob, aliases)
    digest = sha(data)
    require(digest == spec["sha256"] and not PRIVATE.search(data), "unexpected output: " + name)
    if spec["kind"] in ("loader", "svs"):
        require(data == blob, "external library changed")
    if spec["kind"] != "svs":
        require(not VENDOR.search(data), "unreviewed vendor path: " + name)
    target = files / digest
    with target.open("xb") as writer:
        writer.write(data)
    target.chmod(0o755)
    if prefixes or tags:
        compare_abi(src, target, tags)
    return dict(
        name=name, sha256=digest, bytes=len(data), source_prefixes=prefixes, changed_runpath_tags=tags
    )


def build(doc, args, work, kit):
    files = kit / "files"
    files.mkdir(parents=True)
    extract(doc, work)
    order = []
    rows = []
    for i, spec in enumerate(doc["members"]):
        if spec["kind"] == "engine":
            order.append("@engine")
            continue
        aliases = [Path(name).name for name, idx in doc["aliases"].items() if idx == i]
        src = prepare(i, spec, doc, args, work)
        row = install(src, spec, aliases, files)
        rows.append(row)
        order.append(row["sha256"])
    aliases = {name: order[i] for name, i in doc["aliases"].items()}
    (kit / "runtime.json").write_text(json.dumps(dict(order=order, files=aliases), indent=2) + "\n")
    validate_meta(kit)
    return dict(
        image=doc["image"],
        image_objects=87,
        external_objects=2,
        aliases=len(aliases),
        bytes=sum(r["bytes"] for r in rows),
        runtime_sha256=sha((kit / "runtime.json").read_bytes()),
        objects=rows,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loader", type=Path, required=True, help="rebuilt ELF loader")
    parser.add_argument("--svs", type=Path, required=True, help="unaltered upstream SVS shared object")
    parser.add_argument("--split", type=Path, default=HERE.parent / "native/lingua/split.py")
    parser.add_argument("--model", type=Path, help="also save the separate test model")
    parser.add_argument("output", type=Path, help="new directory for files/ and runtime.json")
    args = parser.parse_args()
    doc = read_recipe()
    out = args.output
    require(not out.exists() and not out.is_symlink(), "output must be a new directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with (
        tempfile.TemporaryDirectory(prefix="milvus-image-") as tmp,
        tempfile.TemporaryDirectory(dir=out.parent) as stage,
    ):
        kit = Path(stage) / "kit"
        report = build(doc, args, Path(tmp), kit)
        if args.model is not None:
            with args.model.open("xb") as model:
                model.write((Path(tmp) / "lingua.bin").read_bytes())
        kit.rename(out)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
