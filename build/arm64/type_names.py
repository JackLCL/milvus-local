"""Derive redundant symbol bytes from the same executable's Go ABI descriptors."""

import base64
import collections
import hashlib
import re
import struct
from pathlib import Path


def string(x, p):
    n = 0
    for j in range(5):
        b = x[p]
        p += 1
        n |= (b & 127) << (7 * j)
        if b < 128:
            if p + n > len(x):
                raise ValueError("length")
            return x[p : p + n], p + n
    raise ValueError("varint")


def namedata(x):
    f = x[0]
    if f & ~11:
        return None
    name, p = string(x, 1)
    tag, p = string(x, p) if f & 2 else (b"", p)
    if not name or p != len(x):
        return None
    src = (
        b".namedata."
        + name
        + (b"." if f & 1 else b"-")
        + tag
        + (b".embedded" if f & 8 else b"")
    )
    h = hashlib.sha256(src).digest()
    return bytes([h[0] ^ 255]) + h[1:6]


def make(m, base):
    header = struct.unpack_from("<Q",m,base+40)[0]
    entsize, nsec = struct.unpack_from("<HH",m,base+58)
    def section(idx):
        assert idx < nsec
        addr,offset,count = struct.unpack_from("<QQQ",m,base+header+idx*entsize+16)
        return addr,base+offset,m[base+offset:base+offset+count]
    from layout import sections
    parts={key:(p,n) for p,n,key,_ in sections(m,base)}
    vbase,pos,ro=section(16)
    assert (pos,len(ro))==parts[".rodata"]
    sympos,ns=parts[".dynsym"]
    strpos,nt=parts[".dynstr"]
    syms=m[sympos:sympos+ns]
    names=m[strpos:strpos+nt]
    assert not re.search(rb"type:(?:\.AAAAAAAA|AAAAA[A-P]..)\0", names)
    pat = re.compile(rb"type:(\.?)([A-Za-z0-9+/]{8})\0")
    edits = {}
    stats = collections.Counter()
    for i, info, other, k, v, size in struct.iter_unpack("<IBBHQQ", syms):
        if k != 16:
            continue
        hit = pat.match(names, i)
        if not hit:
            continue
        p = v - vbase
        assert p >= 0 and p + size <= len(ro)
        val = base64.b64decode(hit.group(2), validate=True)
        if hit.group(1):
            try:
                if size < 2 or namedata(ro[p : p + size]) != val:
                    continue
            except (IndexError, ValueError):
                continue
            edits[i] = bytes(6)
            stats["namedata"] += 1
        elif size >= 48 and val[:4] == ro[p + 16 : p + 20]:
            edits[i] = bytes(4) + val[4:]
            stats["type"] += 1
    blob = []

    def encode(hit):
        blob.append(
            edits.pop(hit.start(), base64.b64decode(hit.group(2), validate=True))
        )
        return b"\2" if hit.group(1) else b"\1"

    body = pat.sub(encode, names)
    assert not edits and not names.count(1) and not names.count(2)
    tail = b"".join(reversed(blob))
    result = body + bytes(len(names) - len(body) - len(tail)) + tail

    params=dict(BASE=vbase,POS=pos,N=len(ro),SYM=sympos,STR=strpos,NS=ns,NT=nt,NAMES=stats["namedata"],TYPES=stats["type"])
    Path("src/abi.h").write_text("".join(f"#define RA_{k} {v}u\n" for k,v in params.items()))
    return result
