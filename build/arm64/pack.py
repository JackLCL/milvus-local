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
from machine import emit_counts, words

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
    if p==0 and mode==0:
        return share_cli(m,src),58
    if mode == 0 and n==21307392 and digest(src)=="4dd306eecd2578d7d72cbc0b9c6878a1c2eab3bd213f4445e539f55f7b85b4ad":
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
    tuned = {2: "111", 4: "400", 5: "111", 6: "000", 7: "222", 13: "301", 14: "022", 16: "202"}
    if i in tuned:
        lc,lp,pb = tuned[i]
        cmd = ["xz","-T1","-c",f"--lzma2=preset=8e,lc={lc},lp={lp},pb={pb},mf=bt3"]
    elif team in ("go", "native"):
        option = "dict=128MiB,depth=256" if team == "native" else "dict=64MiB"
        cmd = ["xz", "-T1", "-c", "--lzma2=preset=9e,lc=2,lp=2,pb=2,mf=bt3,"+option]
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
        lc,lp,pb = {"native-extra": "212", "go-other": "222", "native-names": "400"}.get(team, "300")
        cmd = ["xz","-T1","-c",f"--lzma2=preset=8e,lc={lc},lp={lp},pb={pb}"]
    data = sp.check_output(cmd, input=src)
    assert lzma.decompress(data, memlimit=132 << 20) == src
    return data


def pack(new, out, manifest):
    engine = digest(new)
    plans, gh, pc = layout(new, gethash)
    hashes = {h[2]: h for h in gh}
    optimized=metadata(new,plans,pc)
    from machine import COUNTS
    COUNTS[:] = [[0]*17 for _ in COUNTS]
    native = native_rows(new, plans, lib)
    native.update(native_symbols(new, plans, hashes, lib))
    keys = sorted(plans, key=lambda k: -sum(n for _, n, _ in plans[k]))

    # Merge the CPU instruction ranges before compressing them. Keep the
    # individual offsets and modes so the decoder can invert each transform.
    order = []
    for team in ("go", "native"):
        rows = [r for key in keys if key[0] == team for r in plans[key]]
        assert rows and all(mode == 70 for _, _, mode in rows)
        plans[team, 0] = rows
        order.append((team, 0))
    keys = order + [k for k in keys if k[0] not in ("go", "native")]
    assert len(keys) == len(manifest["streams"]) == 17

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
        return encoded, compress(team, keys.index(key), src, encoded)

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
    (out / "payload").write_bytes(bytes.fromhex(engine)+payload)
    (out / "streams.json").write_text(json.dumps(streams))
    print("Payload", len(payload),flush=True)

    assert all({"size": a["new"], "sha256": a["sha256"]} == b for a,b in zip(streams, manifest["streams"])), "stream mismatch"


if __name__ == "__main__":
    elf, out = map(Path, sys.argv[1:])
    manifest=json.loads(Path(__file__).with_name("manifest.json").read_text())
    with elf.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as new:
        assert {"size":len(new),"sha256":digest(new)}==manifest["executable"]
        pack(new, out, manifest)
