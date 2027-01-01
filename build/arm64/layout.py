import collections
import struct
from pathlib import Path


def entries(m):
    magic, c, s = struct.unpack("<8sII", m[-16:])
    assert magic == b"MLVSELF1" and s == 256
    return {
        o: (n, Path(k.rstrip(b"\0").decode()).name)
        for o, n, k in reversed(
            list(struct.iter_unpack("<QQ240s", m[-16 - s * c : -16]))
        )
    }


def sections(m, o=0):
    if m[o : o + 6] != b"\x7fELF\x02\x01":
        return []
    off = struct.unpack_from("<Q", m, o + 40)[0]
    b, c, i = struct.unpack_from("<HHH", m, o + 58)
    if not off or not i or not c:
        return []
    sh = [struct.unpack_from("<IIQQQQIIQQ", m, o + off + b * k) for k in range(c)]
    s = sh[i]
    ss = m[o + s[4] : o + s[4] + s[5]]
    return [
        (o + t[4], t[5], ss[t[0] : ss.index(0, t[0])].decode(errors="replace"), t[2])
        for t in sh
        if t[1] not in (0, 8) and t[5] > 0
    ]


LIMIT = 32 << 20


def catalog(m):
    # The launcher and inter-section padding are part of the lossless payload.
    parts = []
    for o, (n, k) in sorted(entries(m).items()):
        assert n > 0 and o + n <= len(m)
        for pos, size, sname, flags in sections(m, o):
            if size < 4096:
                continue
            assert pos >= o and pos + size <= o + n
            parts.append((pos, size, sname, k))
    prev = 0
    for pos, size, sname, k in sorted(parts):
        assert pos >= prev
        if pos > prev:
            yield (prev, pos - prev, "other", k)
        yield pos, size, sname, k
        prev = pos + size
    if prev < len(m):
        yield prev, len(m) - prev, "other", "end"


def go_table(m, o):
    a = next(p for p, n, s, t in sections(m, o) if s == ".mlvspc")
    meta = struct.unpack_from("<IIQQQQIIQQ", m, a)
    h = struct.unpack_from("<16sHHIQQQIHHHHHH", m, o)

    def va(addr):
        for i in range(h[10]):
            typ, flags, p, v, _, n, r, align = struct.unpack_from(
                "<IIQQQQQQ", m, o + h[5] + i * h[9]
            )
            if typ == 1 and v <= addr < v + n:
                return o + p + addr - v
        raise ValueError(addr)

    hdr = struct.unpack_from("<I4B8Q", m, va(meta[3]))
    assert hdr[:5] == (0xFFFFFFF1, 0, 0, 4, 8)
    return va(meta[3] + hdr[-2]), va(meta[3] + hdr[-1]), hdr[5]


def split(items, code=False):
    rows = []
    size = 0
    for p, n, mo in items:
        if not code and size + n > LIMIT and rows:
            yield rows
            rows = []
            size = 0
        while n:
            qty = min(n, LIMIT - size)
            assert not mo or code or qty == n
            rows.append((p, qty, mo))
            size += qty
            n -= qty
            p += qty
            if size == LIMIT:
                yield rows
                size = 0
                rows = []
    if rows:
        yield rows


def layout(m, gethash):
    modules = entries(m)
    fields = {}
    for o, (length, nm) in sorted(modules.items()):
        r = gethash(m, sections(m, o))
        if r:
            fields[r[0]] = r
        if nm == "milvus":
            pc, pcln, nf = go_table(m, o)
            go_block = (o, o + length)
    g = collections.defaultdict(list)
    for p, n, s, k in catalog(m):
        key = "go" if go_block[0] <= p < go_block[1] else "native"
        if s == ".text":
            g[key].append((p, n, 70))
            continue
        if p in fields:
            assert n == fields[p][1]
            g["misc"].append((p, 16, 0))
            continue
        if p < pcln < p + n:
            assert p < pc < pcln
            g["go-pctab"].append((p, pcln - p, 0))
            g["go-func"].append((pcln, p + n - pcln, 1000 + nf))
            continue
        mo = {
            ".dynsym": 20,
            ".rela.dyn": 21,
            ".rela.plt": 21,
            ".eh_frame_hdr": 22,
            ".eh_frame": 23,
            ".data.rel.ro": 24,
            ".typelink": 27,
            ".itablink": 24,
            ".got.plt": 26,
            ".got": 24,
        }.get(s, 0)
        if s == "other":
            team = "misc"
        elif s == ".dynstr":
            team = key + "-names"
        elif s == ".rodata":
            team = "icu" if k.startswith("libicudata") else key + "-rodata"
        elif s == ".eh_frame" or s == ".gcc_except_table":
            team = "unwind"
        elif s in [".dynsym", ".rela.dyn", ".rela.plt", ".eh_frame_hdr"]:
            team = key + "-fields"
        elif key == "go":
            team = "go-other"
        else:
            team = "native-extra"
        g[team].append((p, n, mo if n<=LIMIT else 0))
    # Keep the two adjacent Jieba dictionaries together even when debug
    # section boundaries differ between the bundled and portable cores.
    import hashlib
    core=next(p for p,(_,k) in modules.items() if k=="libmilvus_core.so")
    start,span=core+0x351e000,21307392
    if hashlib.sha256(m[start:start+span]).hexdigest()=="4dd306eecd2578d7d72cbc0b9c6878a1c2eab3bd213f4445e539f55f7b85b4ad":
        r=g["native-rodata"];i=next(i for i,(p,n,_) in enumerate(r) if p==start)
        a,b=r[i:i+2]
        assert a[0]+a[1]==b[0] and a[1]+b[1]>=span
        tail=a[1]+b[1]-span
        r[i:i+2]=[(start,span,0)]+([(start+span,tail,0)] if tail else [])
    plans = {}
    for key, rows in g.items():
        for idx, block in enumerate(split(rows, key in ("go", "native"))):
            plans[key, idx] = block
    return plans, list(fields.values()), (pc, pcln, nf)


def pctab(m, pc0, pc, pcln, nf):
    # Go variable-length records, grouped then split into value / PC fields.
    pos = {0: 10}
    for i in range(nf):
        off = struct.unpack_from("<I", m, pcln + i * 8 + 4)[0] + pcln
        parts = struct.unpack_from("<4I", m, off + 16)
        assert parts[3] <= 9
        more = struct.unpack_from("<%sI" % parts[3], m, off + 44)
        for t, o in enumerate(parts[:3] + more):
            if o:
                pos.setdefault(o, t)
    groups = [(bytearray(), bytearray()) for _ in range(12)]
    pairs = sorted(pos.items())
    for (start, t), (end, _) in zip(pairs, pairs[1:] + [(pcln - pc, 0)]):
        assert start < end <= pcln - pc
        a, b = groups[t]
        stream = a
        for c in m[pc + start : pc + end]:
            stream.append(c)
            if c < 128:
                stream = b if stream is a else a
    out = bytearray(m[pc0:pc])
    rows = [(pc0, len(out), 0)]
    for t, (a, b) in enumerate(groups):
        if not a:
            continue
        rows.append((pc0 + len(out), len(a), 40 + t))
        out += a
        if b:
            rows.append((pc0 + len(out), len(b), 0))
            out += b
    assert len(out) == pcln - pc0
    return rows, bytes(out)
