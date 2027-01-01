"""Encode the assembled ELF from scratch. No reference executable is required."""
import ctypes as C
import hashlib
import json
import lzma
import mmap
import os
import struct
import subprocess as sp
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from layout import layout, pctab
from relro import native_rows
from native_symbols import native_symbols
from dynsym import encode_symbols
from metadata import share_cli, metadata
from type_names import make as make_names
from layout import entries
from machine import machine_rows, emit_counts, encode, RECIPES, words

if not __debug__:
    raise RuntimeError("Build checks are required")
lib = C.CDLL("./fields.so")
lib.trans.argtypes = (C.c_void_p, C.c_size_t, C.c_int, C.c_int)
lib.rebuild.argtypes = lib.order_symbols.argtypes = (C.c_void_p, C.c_size_t) * 3


def digest(b):
    return hashlib.sha256(b).hexdigest()


def gethash(m, parts):
    ranges = {s: (p, n) for p, n, s, t in parts}
    keys = [".gnu.hash", ".dynsym", ".dynstr"]
    if not all(k in ranges for k in keys):
        return
    (g, ng), (s, ns), (t, nt) = [ranges[k] for k in keys]
    if ng < 4096:
        return
    buf = C.create_string_buffer(m[g : g + 16], ng)
    if (
        lib.rebuild(buf, ng, m[s : s + ns], ns, m[t : t + nt], nt)
        and buf.raw == m[g : g + ng]
    ):
        return g, ng, s, ns, t, nt


def transform(m, hashes, p, n, mode):
    src = m[p : p + n]
    if 600<=mode<684:
        return encode(src,mode),mode
    if p==0 and mode==0:
        return share_cli(m,src),58
    if mode == 0 and n==20294528:
        value=words(src)
        buf=C.create_string_buffer(value,n)
        assert lib.trans(buf,n,56,0) and buf.raw==src
        return value,56
    if mode == 0:
        return src, mode
    buf = C.create_string_buffer(src, n)
    if mode == 23 and n > 512 and lib.trans(buf, n, 28, 1):
        mode = 28
    elif mode == 20 and p in hashes and n >= 65536:
        # Restore the pre-sort rank within each GNU hash bucket before publishing.
        g, ng, s, ns, t, nt = hashes[p]
        assert ns == n
        h = C.create_string_buffer(m[g : g + ng], ng)
        nb, first, bloom, shift = struct.unpack_from("<4I", h)
        ds = np.frombuffer(src, dtype="<u4").reshape(-1, 6).copy()
        if not ds[first:, 3].any() and first < len(ds):
            starts = np.frombuffer(h, dtype="<u4", offset=16 + 8 * bloom, count=nb)
            starts = starts[starts != 0]
            lengths = np.diff(np.append(starts, len(ds))).astype(int)
            assert first == starts[0] and (lengths > 0).all()
            ds[first:, 3] = np.arange(first, len(ds), dtype=np.uint32) - np.repeat(
                starts, lengths
            )
            idx = ds[first:, 2].argsort(kind="stable") + first
            buf = C.create_string_buffer(
                np.vstack((ds[:first, :], ds[idx, :])).tobytes(), n
            )
            mode = 30
        assert lib.trans(buf, n, mode, 1)
    else:
        buf = C.create_string_buffer(src, n)
        assert lib.trans(buf, n, mode, 1)
    raw = buf.raw
    assert lib.trans(buf, n, mode, 0)
    if mode == 30:
        assert lib.order_symbols(h, ng, buf, n, m[t : t + nt], nt)
    assert buf.raw == src
    return raw, mode


def compress(team, i, src, rows):
    # Replay selected recipe families, clipping adaptive boundaries to the new ELF.
    spans = {
        "go-func": [(3, "000"), (11, "400"), (23, "000"), (32, "022")],
        "go-rodata": [(3, "301"), (20, "133"), (23, "300"), (32, "133")],
        "unwind": [(11, "122"), (15, "100"), (23, "133"), (32, "122")],
        "native-fields": [(4, "400"), (17, "000"), (20, "400"), (32, "000")],
        "go-fields": [(2, "400"), (32, "000")],
    }
    if team in ("go","native"):
        opts=RECIPES[team]
        cuts=[a for a in opts[:-1] if int(a.split(":")[0])<len(src)]
        cmd=["./solid",*cuts,str(len(src))+":"+opts[-1].split(":")[1]]
    elif team == "go-pctab" and len(rows) > 5:
        # Head and first varint values, then PC records, then short tail records.
        early = rows[0][1] + rows[1][1]
        tail = sum(n for p, n, t in rows[:-4])
        if tail <= early:
            tail = early
        cmd = ["./adapt", f"{early}:002"]
        if tail > early:
            cmd.append(f"{tail}:100")
        cmd.append(f"{len(src)}:400")
    elif team in spans:
        cmd = ["./adapt"]
        for cut, opt in spans[team]:
            end = min(len(src), cut << 20)
            cmd.append(f"{end}:{opt}")
            if end == len(src):
                break
    else:
        params = {
            "native": "400",
            "go": "400",
            "go-names": "300",
            "private": "212",
            "go-other": "222",
            "icu": "111",
            "native-names": "400",
            "misc": "400",
        }
        lc, lp, pb = params.get(team, "300")
        mf = (
            ",mf=bt3"
            if (team == "go" and i != 1) or (team == "native" and i != 4)
            else ""
        )
        cmd = ["xz", "-T1", "-c"]
        if team in ("misc", "image-code"):
            cmd.append("--x86")
        cmd.append(f"--lzma2=preset=8e,lc={lc},lp={lp},pb={pb}{mf}")
    cache = os.getenv("C2_XZ_CACHE")
    if cache:
        key = digest(src + repr(cmd).encode())
        path = Path(cache) / (key + ".xz")
        if path.exists():
            data = path.read_bytes()
            assert lzma.decompress(data, memlimit=(98 if team in ("go","native") else 34) << 20) == src
            return data
    data = sp.check_output(cmd, input=src)
    if cache:
        tmp = path.with_suffix(".tmp" + str(os.getpid()))
        tmp.write_bytes(data)
        tmp.replace(path)
    assert lzma.decompress(data, memlimit=(98 if team in ("go","native") else 34) << 20) == src
    return data


def pack(new, out, manifest):
    engine = digest(new)
    plans, gh, pc = layout(new, gethash)
    hashes = {h[2]: h for h in gh}
    optimized=metadata(new,plans,pc)
    index = Path(__file__).resolve().parents[1] / ".cache/kit/runtime.json"
    image = digest(index.read_bytes()) == "89765adcfe0ea054aeba4ba51f23b1147a9cc9bb3c2779d62b0061b244aaf171"
    machine_rows(plans, image=image)
    native = native_rows(new, plans, lib)
    native.update(native_symbols(new, plans, hashes, lib))
    keys = sorted(plans, key=lambda k: -sum(n for _, n, _ in plans[k]))

    def process(key):
        team, i = key
        rows = plans[key]
        print("encoding", team, i, flush=True)
        if team in optimized:
            encoded,src=optimized[team]
        elif team=="go-names":
            (p,n,mode),=rows
            offset=next(p for p,(_,key) in entries(new).items() if key=="milvus")
            encoded,src=[(p,n,57)],make_names(new,offset)
            assert len(src)==n
        else:
            parts = []
            encoded = []
            for p, n, t in rows:
                part, mode = native[p] if p in native else transform(new, hashes, p, n, t)
                if team == "go-fields" and mode == 30:
                    part, mode = encode_symbols(new, hashes[p], pc, part, lib)
                encoded.append((p, n, mode))
                parts.append(part)
            src = b"".join(parts)
        return encoded, compress(team, i, src, encoded)

    payload = bytearray(
        struct.pack("<8sQII", b"ELPXZ001", len(new), len(keys), len(gh))
    )
    for h in gh:
        payload += struct.pack("<6I", *h)
    streams = []
    with ThreadPoolExecutor(max_workers=int(os.environ.get("WORKERS", "4"))) as pool:
        for key, (rows, z) in zip(keys, pool.map(process, keys)):
            n = sum(r[1] for r in rows)
            payload += struct.pack("<III", n, len(z), len(rows))
            for row in rows:
                payload += struct.pack("<III", *row)
            payload += z
            streams.append(
                dict(
                    team=key[0],
                    index=len(streams),
                    new=len(z),
                    sha256=digest(z),
                )
            )
            print("encoded", key, len(z), flush=True)
    emit_counts()
    sp.run(["bash", Path(__file__).parent/"stub.sh", "src", "static"],check=True)
    stub = Path("static/stub").read_bytes()
    tail = bytes.fromhex(engine) + payload
    run = stub + hashlib.sha256(tail).digest() + tail
    meta = dict(
        version=manifest["version"],
        local_version=manifest["local_version"],
        platform=manifest["platform"],
        asset="milvus-local-v{}-{}.run".format(manifest["local_version"], manifest["platform"].replace("/", "-")),
        engine=engine,
        raw=len(new),
        sha256=digest(run),
        bytes=len(run),
        decoder=len(stub),
        payload=len(payload),
        checks=64,
        streams=streams,
    )
    assert digest(new) == engine
    # The pinned curl installer still consumes the original extractor.
    # Ship a second native entry point over exactly the same compressed bytes.
    sp.run(["bash", Path(__file__).parent / "stub.sh", "src", "direct", "--direct"], check=True)
    manual = out / "milvus-amd64.run"
    with manual.open("xb") as f:
        f.write(Path("direct/stub").read_bytes())
        f.write(memoryview(run)[len(stub):])
    manual.chmod(0o700)
    pkg = out / "milvus.run"
    pkg.write_bytes(run)
    pkg.chmod(0o700)
    (out / "release.json").write_text(json.dumps(meta, indent=2) + "\n")
    print("packed", len(run), meta["sha256"], flush=True)


if __name__ == "__main__":
    elf, out = map(Path, sys.argv[1:])
    with elf.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as new:
        pack(new, out, json.loads(elf.with_name("manifest.json").read_text()))
