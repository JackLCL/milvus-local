"""Build the CLI and combine it with freshly compiled Milvus and the pinned runtime."""
from pathlib import Path
import gzip
import hashlib
import io
import json
import os
import shutil
import struct
import subprocess
import tarfile
import tempfile

from local_loader import loader_bytes

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".cache/kit"
BASE = KIT / "base"
def portable_inputs(tmp):
    # Include only declarative defaults and notices. Build an overlay so
    # generated files never enter the working tree.
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as tar:
        items = {
            p.relative_to(BASE).as_posix(): p.read_bytes()
            for d in ("configs", "notices")
            for p in sorted((BASE / d).rglob("*"))
            if p.is_file()
        }
        items["notices/GO-FASTER-FS-LICENSE"] = (
            ROOT / ".cache/storage/fs/LICENSE"
        ).read_bytes()
        items["notices/LOCAL-LOADER"] = (
            b"Milvus Local uses a modified GNU C Library loader (Ubuntu 2.35-0ubuntu3.19). See notices/glibc and native/rtld for the license, source, patch and rebuild instructions.\n"
        )
        for name in ("LICENSE", "NOTICE"):
            items["notices/yaml.v3/" + name] = (ROOT / "third_party/yaml.v3" / name).read_bytes()
        wal = ROOT / "third_party/woodpecker"
        for name in ("LICENSE.txt", "APACHE-LICENSE-2.0.txt", "server/LICENSE"):
            items["notices/woodpecker/" + name] = (wal / name).read_bytes()
        for name, data in items.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))
    generated = tmp / "defaults.go"
    # The outer LZMA2 stream compresses repeated notice text across files.
    data = gzip.compress(b.getvalue(), compresslevel=0, mtime=0)
    generated.write_text(
        'package main\nfunc init() { portableDefaults = "'
        + "".join("\\x%02x" % v for v in data)
        + '" }\n'
    )
    return {str(ROOT / "cmd/milvus/bare_defaults.go"): str(generated)}


def build():
    os.chdir(ROOT)
    output = ROOT / "out"
    output.mkdir(exist_ok=True)
    meta = json.loads((KIT / "runtime.json").read_text())
    files = meta["files"]
    loader = files["/@milvus/runtime/ld-linux-x86-64.so.2"]
    rtld, rtld_sha = loader_bytes(KIT, loader)
    engine = ROOT / ".cache/engine-v2/milvus"
    with tempfile.TemporaryDirectory(dir=output) as scratch:
        tmp = Path(scratch)
        cli = tmp / "cli"
        overlay = tmp / "overlay.json"
        overlay.write_text(json.dumps({"Replace": portable_inputs(tmp)}))
        subprocess.run(["go", "build", "-trimpath", "-buildvcs=false",
                        "-tags", "localbundle,portable", "-overlay", str(overlay),
                        "-ldflags", "-s -w -buildid= -funcalign=1 -X main.loaderSHA=" + rtld_sha,
                        "-o", cli, "./cmd/milvus"],
                       env=dict(os.environ, GOWORK="off", CGO_ENABLED="0", GOARCH="amd64", GOOS="linux"), check=True)
        exe = tmp / "milvus"
        offsets = {}
        with exe.open("xb") as dest:
            dest.write(cli.read_bytes())
            for key in meta["order"]:
                item = engine if key == "@engine" else KIT / "files" / key
                dest.write(bytes(-dest.tell() % 4096))
                if key == loader:
                    offsets[key] = dest.tell(), len(rtld)
                    dest.write(rtld)
                    continue
                offsets[key] = dest.tell(), item.stat().st_size
                with item.open("rb") as src:
                    shutil.copyfileobj(src, dest, 1024 * 1024)
            for name, key in files.items():
                assert len(name.encode()) < 240
                dest.write(struct.pack("<QQ240s", *offsets[key], name.encode()))
            dest.write(struct.pack("<8sII", b"MLVSELF1", len(files), 256))
            os.fchmod(dest.fileno(), 0o700)
            os.fsync(dest.fileno())
        with exe.open("rb") as blob:
            digest = hashlib.file_digest(blob, "sha256").hexdigest()
        # The compiled CLI owns the Local revision. Help needs no instance or data directory.
        info = json.loads(subprocess.check_output([exe, "help", "--json"]))
        manifest = dict(sha256=digest, bytes=exe.stat().st_size,
                        core=(ROOT/"core.lock").read_text().strip(),
                        version=info["version"], local_version=info["local_version"],
                        platform=info["platform"])
        (tmp/"manifest.json").write_text(json.dumps(manifest, indent=2)+"\n")
        for name in ["milvus", "manifest.json"]:
            (tmp/name).replace(output/name)
        print("Built Milvus Local", manifest)


if __name__ == "__main__":
    build()
