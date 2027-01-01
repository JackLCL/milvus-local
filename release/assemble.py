#!/usr/bin/env python3
"""Stage the verified Linux amd64 build and its exact developer supplements."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "build/compact/lock.json").read_text())
TAG = "v3.0.8-local.2"
ARM = json.loads((ROOT / "release/arm64.json").read_text())["assets"]
BASE = f"milvus-local-{TAG}-linux-amd64"
URL = f"https://github.com/JackLCL/milvus-local/releases/download/{TAG}"


def digest(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"invalid asset {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path, key):
    if digest(path) != LOCK[key]:
        raise ValueError(f"digest mismatch for {path.name}")


def render(out):
    spec = importlib.util.spec_from_file_location("installer_generator", ROOT / "installer/generate.py")
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)
    generator.OUT = out
    return generator.render(URL)


def stage(out, supplements, dest):
    os.umask(0o077)
    if dest.exists() or dest.is_symlink():
        raise ValueError("choose a new staging path")
    archive = LOCK["archive"]
    verify(out / archive, "archive_digest")
    verify(out / "milvus", "expanded_digest")
    verify(supplements / LOCK["overlay"], "overlay_digest")
    names = [LOCK["overlay"], *(BASE + suffix for suffix in (
        "-sources.tar.gz", "-notices.tar.gz", "-relink.tar.zst"
    ))]
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        d = Path(temp) / "assets"
        d.mkdir()
        for name in names:
            digest(supplements / name)
            shutil.copyfile(supplements / name, d / name)
        for name, expected in ARM.items():
            if Path(name).name != name or (d / name).exists():
                raise ValueError(f"unexpected asset {name}")
            parent = ROOT / "installer" if name == "install-arm64.sh" else supplements
            source = parent / name
            if digest(source) != expected:
                raise ValueError(f"digest mismatch for {name}")
            shutil.copyfile(source, d / name)
            if digest(d / name) != expected:
                raise ValueError(f"asset changed during staging: {name}")
        (d / "install-arm64.sh").chmod(0o700)
        shutil.copyfile(out / archive, d / archive)
        (d / archive).chmod(0o700)
        (d / "install.sh").write_text(render(out), encoding="utf-8")
        (d / "install.sh").chmod(0o700)
        verify(d / archive, "archive_digest")
        verify(d / "install.sh", "install_sh")
        verify(d / LOCK["overlay"], "overlay_digest")
        def sums(filename, files):
            (d / filename).write_text("".join(f"{digest(d / name)}  {name}\n" for name in files))
        sums("SHA256SUMS", ["install.sh", archive])
        sums("SHA256SUMS.all", sorted(p.name for p in d.iterdir()))
        d.rename(dest)
    print(digest(dest / "SHA256SUMS.all"), " SHA256SUMS.all")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="output directory from build/compact/ci.sh")
    parser.add_argument("supplements", type=Path, help="native overlay, sources, notices, relink kit and ARM64 inputs")
    parser.add_argument("dest", type=Path, help="new directory under an existing private parent")
    args = parser.parse_args()
    stage(args.out, args.supplements, args.dest)
