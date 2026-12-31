"""No daemon. Test both the release archive and isolated fixtures with the same stub."""

import hashlib
import json
import lzma
import os
import stat
import struct
import subprocess as sp
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

if not __debug__:
    raise RuntimeError("Test checks are required")
package, result = map(lambda p: Path(p).resolve(), sys.argv[1:])
result.mkdir(mode=0o700)
src = package / "milvus.run"
report = {"status": "FAIL", "tests": []}
ok = report["tests"].append


def sha(p):
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def run(cmd, dst):
    p = sp.run([cmd, dst], cwd=dst.parent, capture_output=True, timeout=160)
    assert p.returncode in (0, 1), p
    return p.returncode


def info(p):
    st = p.lstat()
    return st.st_ino, st.st_ctime_ns, st.st_mtime_ns, st.st_size, st.st_mode, st.st_uid


def release(d, meta):
    target = d / "milvus"
    corrupt = d / "corrupt.run"
    with src.open("rb") as f:
        corrupt.write_bytes(f.read(meta["decoder"] + 256))
    corrupt.chmod(0o700)
    assert run(corrupt, target) == 1 and not target.exists()
    ok("truncation_before_install")
    corrupt.unlink()
    start = time.monotonic()
    assert run(src, target) == 0
    report["extract_s"] = round(time.monotonic() - start, 3)
    assert (
        list(d.iterdir()) == [target] and stat.S_IMODE(target.stat().st_mode) == 0o700
    )
    assert target.stat().st_size == meta["raw"] and sha(target) == meta["engine"]
    ok("real_install")
    first = info(target)
    start = time.monotonic()
    assert run(src, target) == 0
    report["repeat_s"] = round(time.monotonic() - start, 3)
    assert (
        info(target) == first
        and sha(target) == meta["engine"]
        and list(d.iterdir()) == [target]
    )
    ok("real_repeat_identical_inode_times_hash")
    with target.open("r+b") as f:
        f.seek(-1, 2)
        byte = f.read(1)[0]
        f.seek(-1, 2)
        f.write(bytes([byte ^ 1]))
    changed = info(target)
    assert run(src, target) == 1 and info(target) == changed
    with target.open("rb") as f:
        f.seek(-1, 2)
        assert f.read(1) == bytes([byte ^ 1])
    ok("real_single_byte_target_corruption")
    target.unlink()


def fixtures(d, stub):
    data = bytes(range(256)) * 600
    dst = d / "milvus"
    exe = d / "input.run"

    def seal(body, data=data):
        inner = hashlib.sha256(data).digest() + body
        return stub + hashlib.sha256(inner).digest() + inner

    def body(raw=data, rows=None):
        z = lzma.compress(raw, preset=1)
        if rows is None:
            rows = [(0, len(raw), 0)]
        h = struct.pack(
            "<8sQ5I", b"ELPXZ001", len(raw), 1, 0, len(raw), len(z), len(rows)
        )
        return h + b"".join(struct.pack("<3I", *row) for row in rows) + z

    def write(path, blob):
        path.write_bytes(blob)
        path.chmod(0o700)

    valid = seal(body())
    for name, blob in {
        "short": valid[:-30],
        "payload_damage": valid[:-1] + bytes([valid[-1] ^ 1]),
        "appended": valid + b"abc",
        "bad_stream": seal(body()[:-4]),
        "wrong_digest": seal(body(), data[:-1]),
        "unknown_mode": seal(body(rows=[(0, len(data), 200)])),
        "overlap": seal(body(rows=[(0, 1, 0), (0, len(data) - 1, 0)])),
    }.items():
        write(exe, blob)
        assert run(exe, dst) == 1 and list(d.iterdir()) == [exe], name
        ok(name)
    write(exe, valid)
    assert run(exe, dst) == 0 and dst.read_bytes() == data
    ok("synthetic_install")

    def refused(name, cmd=exe, target=dst):
        before = info(target)
        assert run(cmd, target) == 1 and info(target) == before, name
        ok(name)

    refused("archive_itself", target=exe)
    broken = d / "bad.run"
    write(broken, valid[:-1])
    refused("corrupt_package_on_repeat", broken)
    broken.unlink()
    for perm in [
        0o000,
        0o500,
        0o600,
        0o755,
        0o777,
        0o770,
        0o707,
        0o4700,
        0o2700,
        0o1700,
    ]:
        dst.chmod(perm)
        refused("mode_" + oct(perm))
    dst.chmod(0o700)
    d.chmod(0o770)
    try:
        refused("unsafe_parent")
        absent = d / "missing"
        assert run(exe, absent) == 1 and not absent.exists()
        ok("unsafe_parent_new_target")
    finally:
        d.chmod(0o700)
    link = d / "alias"
    os.link(dst, link)
    refused("hardlink")
    link.unlink()
    link.symlink_to(dst)
    refused("symlink", target=link)
    link.unlink()
    link.symlink_to(d)
    refused("directory_symlink", target=link / "milvus")
    child = d / "real subdir"
    child.mkdir(mode=0o755)
    assert run(exe, link / child.name / "new") == 1 and not list(child.iterdir())
    ok("ancestor_symlink")
    child.rmdir()
    link.unlink()
    link.symlink_to(d / "nonexistent")
    refused("dangling_link", target=link)
    link.unlink()
    os.mkfifo(link, 0o700)
    refused("fifo", target=link)
    link.unlink()
    link.mkdir(mode=0o700)
    refused("directory", target=link)
    link.rmdir()
    assert dst.read_bytes() == data
    dst.write_bytes(b"personal file")
    refused("user_file")
    assert dst.read_bytes() == b"personal file"
    dst.unlink()
    commands = []
    values = [bytes([i]) * (1 << 20) for i in range(4)]
    for i, raw in enumerate(values):
        cmd = d / f"candidate-{i}.run"
        write(cmd, seal(body(raw), raw))
        commands.append(cmd)

    def race(cmds):
        barrier = Barrier(len(cmds))

        def task(cmd):
            barrier.wait(timeout=10)
            return run(cmd, dst)

        with ThreadPoolExecutor(max_workers=len(cmds)) as pool:
            return list(pool.map(task, cmds))

    assert race(commands[:1] * 4) == [0] * 4 and dst.read_bytes() == values[0]
    ok("same_package_race")
    refused("other_package", commands[1])
    assert dst.read_bytes() == values[0]
    dst.unlink()
    for _ in range(4):
        results = race(commands)
        assert (
            sorted(results) == [0, 1, 1, 1]
            and dst.read_bytes() == values[results.index(0)]
        )
        dst.unlink()
    ok("different_packages_race")
    assert set(d.iterdir()) == set(commands + [exe])
    ok("no_temp_files")


try:
    meta = json.loads((package / "release.json").read_text())
    assert sha(src) == meta["sha256"] and src.stat().st_size == meta["bytes"]
    report.update({k: meta[k] for k in ("engine", "raw", "sha256", "bytes", "decoder")})
    with tempfile.TemporaryDirectory(dir=result) as td:
        with src.open("rb") as f:
            fixtures(Path(td), f.read(meta["decoder"]))
    with tempfile.TemporaryDirectory(dir=result) as td:
        release(Path(td), meta)
    report["status"] = "PASS"
finally:
    report["passed"] = len(report["tests"])
    (result / "summary.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))
