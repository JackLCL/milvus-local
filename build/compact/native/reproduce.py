#!/usr/bin/env python3
"""Offline Common and Knowhere rebuild from upstream sources and prepared dependencies."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
PROFILE = HERE.parent / "profile" if (HERE.parent / "profile").is_dir() else HERE.parent
sys.path[:0] = [str(HERE), str(PROFILE)]
from content import tree
from compact import LOCK, require, validate


def stage(ref, source, archive):
    validate(archive, LOCK["stock_kit"])
    work = ref.parent
    subprocess.run(["tar", "-C", work, "-xzf", archive, "--no-same-owner"], check=True)
    kit = work / "kit"
    validate(kit / "runtime.json", LOCK["stock_runtime"])
    for target, key in json.loads((kit / "runtime.json").read_text())["files"].items():
        if key == "@engine":
            continue
        src = kit / "files" / key
        dst = ref / Path(target).name
        if not dst.exists():
            validate(src, key)
            os.link(src, dst)
        else:
            require(os.path.samefile(src, dst), "Ambiguous link aliases")
    for name in ["milvus-common", "knowhere", "svs"]:
        info = json.loads((HERE / "sources.json").read_text())[name]
        path = source / (name + ".tar.gz")
        validate(path, info["sha256"])
        dest = work / name
        dest.mkdir()
        subprocess.run(
            ["tar", "-C", dest, "-xzf", path, "--strip-components=1", "--no-same-owner"], check=True
        )
    validate(
        work / "svs/lib/libsvs_runtime.so.0.5.1",
        "407dac16ff78399a50ff022a0904eb7bc8d312d15fafe6eb1dd5fd339202ed08",
    )


def main():
    os.umask(0o077)
    os.environ.pop("TAR_OPTIONS", None)
    os.environ.pop("GZIP", None)
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("sysroot", "state", "stock", "public-build", "out"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--prepare-only", action="store_true")
    p.add_argument("--component", choices=["milvus-common", "knowhere"])
    a = p.parse_args()
    require(1 <= a.jobs <= 32, "Expected 1 to 32 compiler jobs")
    host = a.sysroot.resolve()
    state = a.state.resolve()
    work = a.out.absolute()
    work.mkdir(mode=0o700)
    for name in ["ref", "home", "tmp", "aio-local/include", "aio-local/lib"]:
        (work / name).mkdir(parents=True)
    (work / "aio-local/include/libaio.h").symlink_to("/usr/include/libaio.h")
    (work / "aio-local/lib/libaio.so").symlink_to("/usr/lib/x86_64-linux-gnu/libaio.so")
    validate(a.public_build / "native_paths.py", LOCK["native_paths"])
    validate(
        state / "gcc/bin/x86_64-conda-linux-gnu-g++",
        "dd5d23a30a7009422bfa7ff292f9bca03553e3bf71e2c2fd151c2fd9a735803a",
    )
    stage(work / "ref", state / "cmake-inputs", a.stock)
    # This synthetic path reserves the source-prefix width used by the amd64 ELF layout.
    root = Path("/root/" + "n" * 81)
    args = [
        "bwrap",
        "--unshare-net",
        "--unshare-pid",
        "--die-with-parent",
        "--ro-bind",
        host / "usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--ro-bind",
        state / "gcc",
        root / "gcc",
        "--ro-bind",
        work / "aio-local",
        root / "aio-local",
    ]
    packages = json.loads((HERE / "conan.json").read_text())
    for name, spec in packages.items():
        rel = Path(".conan-source/p/b") / name / "p"
        require(tree(state / rel) == spec["content"], "Wrong package content: " + spec["reference"])
        args += ["--ro-bind", state / rel, root / rel]
    for name in ("milvus-common", "knowhere", "svs"):
        args += ["--ro-bind", work / name, root / "cmake-inputs" / name]
    args += [
        "--ro-bind",
        work / "ref",
        "/ref",
        "--ro-bind",
        HERE,
        "/recipe",
        "--ro-bind",
        PROFILE,
        "/profile",
        "--ro-bind",
        a.public_build.resolve(),
        "/public",
        "--bind",
        work,
        "/work",
        "--bind",
        work / "tmp",
        "/tmp",
        "--chdir",
        "/work",
    ]
    env = dict(
        PATH="/usr/bin:/bin",
        HOME="/work/home",
        TMPDIR="/tmp",
        CPLUS_INCLUDE_PATH=str(root / "aio-local/include"),
        JOBS=str(a.jobs),
        LC_ALL="C",
    )
    subprocess.run(
        args
        + [
            "python3",
            "-IBS",
            "-c",
            'import sys;sys.path.insert(0,"/recipe");from rebuild import tasks;'
            'print("Units",len(tasks("milvus-common")),len(tasks("knowhere")))',
        ],
        check=True,
        env=env,
    )
    print(
        "PASS pinned source archives, stock kit, compiler and",
        len(packages),
        "dependency trees",
        flush=True,
    )
    if a.prepare_only:
        return
    for name in [a.component] if a.component else ("milvus-common", "knowhere"):
        for script in ("rebuild", "assemble"):
            subprocess.run(
                args + ["python3", "-IBS", "/recipe/" + script + ".py", name], check=True, env=env
            )
        obj = "lib" + name + ".so"
        validate(work / "outputs" / obj, LOCK["native"][obj]["after"])


if __name__ == "__main__":
    main()
