#!/usr/bin/env python3
"""Link the x86 CPU profile from the isolated Common and Knowhere build trees."""

from pathlib import Path
import hashlib
import sys
import subprocess as sp

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root), "/public", "/profile"]
from rebuild import graphdoc, state
from native_paths import transform

which = sys.argv[1]
if which not in ("milvus-common", "knowhere"):
    raise SystemExit("unknown component")
name = "lib" + which + ".so"
flags = graphdoc[which]["link"]
cmake = next((state / ".conan-source/p/b").glob("cmake48*/p/bin/cmake"))


def link(target, args):
    p = Path(target)
    p.mkdir(exist_ok=True)
    out = p / name
    args = list(args)
    args[args.index("-o") + 1] = str(out)
    sp.run(args + ["-Wl,-Map=" + str(p / "layout.map")], check=True)
    sp.run(["strip", "--strip-unneeded", out], check=True)
    if target != "ref":
        (p / "path.cmake").write_text('file(RPATH_REMOVE FILE "' + str(out) + '")\n')
        sp.run([cmake, "-P", p / "path.cmake"], check=True)
    print(
        target, name, out.stat().st_size, hashlib.sha256(out.read_bytes()).hexdigest(), flush=True
    )
    return out


if which == "milvus-common":
    flags[1:1] = ["-Wl,-z,noexecstack"]
    flags.insert(flags.index("-shared"), "-Wl,--no-as-needed,/ref/libc.so.6,--as-needed")
    flags.insert(flags.index(next(k for k in flags if k.endswith("/thread_pool.cc.o"))), "aio.o")
    flags.insert(flags.index("-latomic"), "/ref/libaio.so.1")
    archive = next(k for k in flags if k.endswith("/libopenblas.a"))
    if (
        hashlib.sha256(Path(archive).read_bytes()).hexdigest()
        != "2e0d49435198c149a450b58be44d84ebae75de7dce8b32a2c63c1cf09cf4dc6d"
    ):
        raise SystemExit("OpenBLAS archive mismatch")
    link("ref", flags)
    Path("objects").mkdir(exist_ok=True)
    sp.run(["ar", "x", archive], cwd="objects", check=True)
    sp.run([sys.executable, "-IBS", root / "share_openblas.py"], check=True)
    sp.run(["as", "--64", "-o", "share/jumps.o", "share/jumps.S"], check=True)
    flags[flags.index(archive) : flags.index(archive)] = [
        "share/jumps.o",
        "-Wl,-T,share/aliases.ld",
    ]
    output = link("share", flags)
else:
    archives = graphdoc[which]["archives"]
    for target, *items in archives:
        sp.run(["/usr/bin/ar", "rcs", target, *items], check=True)
    if len(archives) != 3:
        raise SystemExit("unexpected static archives")
    flags = [
        "/ref/libmilvus-common.so" if Path(s).name == "libmilvus-common.so" else s for s in flags
    ]
    needed = [
        "libsvs_runtime.so.0",
        "libmilvus-common.so",
        "libfolly.so.0.58.0-dev",
        "libglog.so.2",
        "libstdc++.so.6",
        "libprotobuf.so.27.0.0",
        "libgomp.so.1",
        "libaio.so.1",
        "libm.so.6",
        "libgcc_s.so.1",
        "libc.so.6",
        "ld-linux-x86-64.so.2",
    ]
    i = flags.index("-shared") + 1
    flags[i:i] = ["-Wl,--no-as-needed", *["/ref/" + n for n in needed], "-Wl,--as-needed"]
    output = link("hybrid", flags + ["-Wl,-z,noexecstack,-z,defs,--gc-sections"])

buf, paths, drops = transform(output.read_bytes(), [name])
print("normalized", name, len(buf), hashlib.sha256(buf).hexdigest(), paths, drops, flush=True)
dest = Path("outputs")
dest.mkdir(exist_ok=True)
(dest / name).write_bytes(buf)
import json

lock = json.loads(Path("/profile/lock.json").read_text())["native"][name]
if hashlib.sha256(buf).hexdigest() != lock["after"]:
    raise SystemExit("profile hash mismatch")
print("PASS from upstream translation units", name, flush=True)
