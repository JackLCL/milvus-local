"""Share Go function names with the ELF dynamic string table in Local's private engine.

Pinned stripped GNU ld Linux/amd64 layout only. Never strip/relink the result.
The old read-only Go PC table stays byte-for-byte intact at its original VAs.
The loader maps its complete name pages a second time, directly after a private
prefix of ELF-only strings. Runtime indexing, symbol order, GNU hash chains and
Go plugin exports are unchanged. No unpacker or private decompression buffer.

ELF sections cannot overlap. The original .gopclntab section *header* therefore
travels as .mlvspc, in padding. "debug" reconstructs the conventional contiguous
.gopclntab section in a disposable offline copy, never in the server or installer.
"""

import argparse
import copy
from itertools import zip_longest
import json
from pathlib import Path
import struct

E = struct.Struct("<16sHHIQQQIHHHHHH")
S = struct.Struct("<IIQQQQIIQQ")
P = struct.Struct("<IIQQQQQQ")
D = struct.Struct("<qQ")
U32 = struct.Struct("<I")
SYM = struct.Struct("<IBBHQQ")
GO = struct.Struct("<I4B8Q")
PAGE = 4096
LOAD, RO = 1, 4
# Fields shared by ELF section and program headers have different indices.
STYPE, FLAGS, ADDR, OFF, SIZE, LINK = 1, 2, 3, 4, 5, 6
POFF, VA, PA, FS, MS = 2, 3, 4, 5, 6
ORIG = b".gopclntab"
MARKER = b".mlvspc"
# Dynamic pointers moved by the new layout. Unknown tags must fail the build.
POINTERS = {
    5: ".dynstr",
    6: ".dynsym",
    7: ".rela.dyn",
    23: ".rela.plt",
    0x6FFFFEF5: ".gnu.hash",
    0x6FFFFFF0: ".gnu.version",
    0x6FFFFFFE: ".gnu.version_r",
}
FIXED = {0, 2, 3, 8, 9, 11, 12, 13, 20, 21, 25, 26, 27, 28, 30, 0x6FFFFFFB, 0x6FFFFFFF}


def require(ok, what):
    if not ok:
        raise ValueError("Incompatible or corrupt engine: " + what)


def floor(x):
    return x // PAGE * PAGE


def align(x):
    return -floor(-x)


def cstring(data, off, limit):
    require(0 <= off < limit <= len(data), "string offset")
    return data[off : data.index(0, off, limit)]


class ELF:
    def __init__(self, data):
        self.data = data
        h = self.header = list(E.unpack_from(data))
        require(
            h[0][:7] == b"\x7fELF\x02\x01\x01" and h[1:4] == [2, 62, 1],
            "ELF64 LE x86-64 ET_EXEC",
        )
        require(
            h[5] == E.size
            and h[8:10] == [E.size, P.size]
            and h[11:] == [S.size, 39, 38],
            "ELF layout",
        )
        require(h[6] + S.size * h[12] == len(data), "section header table")
        self.ph = [list(P.unpack_from(data, h[5] + i * P.size)) for i in range(h[10])]
        self.sh = [list(S.unpack_from(data, h[6] + i * S.size)) for i in range(h[12])]
        strings = self.sh[h[13]]
        self.sections = {
            cstring(data, strings[OFF] + s[0], strings[OFF] + strings[SIZE]).decode(): s
            for s in self.sh
        }
        require(len(self.sections) == len(self.sh), "unique section names")
        ranges = sorted(
            (s[OFF], s[OFF] + s[SIZE]) for s in self.sh if s[STYPE] != 8 and s[SIZE]
        )
        last = h[5] + P.size * h[10]
        for start, end in ranges:
            require(last <= start < end <= h[6], "section overlap")
            last = end
        last = 0
        for seg in self.ph:
            if seg[0] != LOAD:
                continue
            require(
                seg[7] == PAGE
                and seg[POFF] % PAGE == seg[VA] % PAGE
                and seg[PA] == seg[VA],
                "PT_LOAD alignment",
            )
            require(
                seg[1] in (RO, 5, 6)
                and last <= floor(seg[VA])
                and seg[FS] <= seg[MS]
                and seg[POFF] + seg[FS] <= len(data),
                "PT_LOAD extent/flags",
            )
            last = align(seg[VA] + seg[MS])
        for sec in self.sh:
            if sec[FLAGS] & 2 and sec[STYPE] != 8:
                require(
                    any(
                        p[0] == LOAD
                        and p[VA] <= sec[ADDR]
                        and sec[ADDR] + sec[SIZE] <= p[VA] + p[FS]
                        and p[POFF] + sec[ADDR] - p[VA] == sec[OFF]
                        for p in self.ph
                    ),
                    "mapped section",
                )

    def section(self, name):
        s = self.sections[name]
        return memoryview(self.data)[s[OFF] : s[OFF] + s[SIZE]]

    def mapped(self, va, size):
        pieces = []
        for p in self.ph:
            if p[0] == LOAD and p[VA] <= va < p[VA] + p[FS]:
                start = p[POFF] + va - p[VA]
                length = min(size, p[VA] + p[FS] - va)
                pieces.append(memoryview(self.data)[start : start + length])
                size -= length
                va += length
                if not size:
                    return b"".join(pieces)
        raise ValueError("incomplete virtual mapping")

    def string(self, off):
        s = self.sections[".dynstr"]
        require(0 <= off < s[SIZE], "dynamic string reference")
        return cstring(self.data, s[OFF] + off, s[OFF] + s[SIZE])

    def name_offsets(self):
        """File offsets of all 32-bit symbol and version name references."""
        sy = self.sections[".dynsym"]
        yield from range(sy[OFF], sy[OFF] + sy[SIZE], SYM.size)
        vr = self.sections[".gnu.version_r"]
        p = vr[OFF]
        stop = p + vr[SIZE]
        for i in range(vr[7]):
            version, num, _, aux, nxt = struct.unpack_from("<HHIII", self.data, p)
            require(
                version == 1 and p + 16 <= stop and aux >= 16 and num > 0, "Verneed"
            )
            yield p + 4
            q = p + aux
            for j in range(num):
                step = U32.unpack_from(self.data, q + 12)[0]
                require(
                    q + 16 <= stop and (step == 0 if j == num - 1 else step >= 16),
                    "Vernaux",
                )
                yield q + 8
                q += step
            require(nxt == 0 if i == vr[7] - 1 else nxt >= 16, "Verneed chain")
            p += nxt

    def dynamic(self):
        return D.iter_unpack(self.section(".dynamic"))


def check_layout(elf):
    ph, secs = elf.ph, elf.sections
    require(
        [p[0] for p in ph]
        == [6, 3, 1, 1, 1, 1, 2, 4, 7, 0x6474E550, 0x6474E551, 0x6474E552],
        "program headers",
    )
    require(
        [p[1] for p in ph[2:6]] == [4, 5, 4, 6]
        and ph[1][POFF] == E.size + 12 * P.size
        and ph[4][FS] == ph[4][MS],
        "load order",
    )
    require(
        [list(secs)[i] for i in (1, 5, 6, 7, 8, 9, 11, 12, 17, 18, 19, 28, 38)]
        == [
            ".interp",
            ".gnu.hash",
            ".dynsym",
            ".dynstr",
            ".gnu.version",
            ".gnu.version_r",
            ".rela.plt",
            ".init",
            ".rodata",
            ".gopclntab",
            ".typelink",
            ".dynamic",
            ".shstrtab",
        ],
        "section order",
    )
    require(
        {name for name, s in secs.items() if s[LINK] == 7}
        == {".dynsym", ".gnu.version_r", ".dynamic"},
        "dynamic string consumers",
    )
    require(
        secs[".dynsym"][9] == SYM.size and secs[".dynamic"][9] == D.size,
        "linker entry sizes",
    )
    require(
        not any(
            sym[3] == 18 or 0 < sym[3] < 12
            for sym in SYM.iter_unpack(elf.section(".dynsym"))
        ),
        "symbols with moved section indices",
    )
    require(b"go1.26.12" in bytes(elf.section(".go.buildinfo")), "Go version")
    for tag, value in elf.dynamic():
        if tag in POINTERS:
            require(value == secs[POINTERS[tag]][ADDR], "dynamic pointer")
        elif tag == 10:
            require(value == secs[".dynstr"][SIZE], "DT_STRSZ")
        else:
            require(tag == 1 or tag in FIXED, "unexpected dynamic tag " + hex(tag))


def shared_names(elf):
    pc = elf.sections[".gopclntab"]
    start = pc[OFF]
    header = GO.unpack_from(elf.data, start)
    names, cu, files, pctab, functab = header[-5:]
    require(
        header[:5] == (0xFFFFFFF1, 0, 0, 1, 8)
        and GO.size == names < cu < files < pctab < functab < pc[SIZE],
        "Go PC header",
    )
    begin = align(start + names)
    end = elf.data.rfind(b"\0", begin, floor(start + cu)) + 1
    require(
        end > begin and elf.ph[4][POFF] < begin < end < elf.ph[4][POFF] + elf.ph[4][FS],
        "Go name extent",
    )
    go = {}
    i = start + names
    while i < end:
        name = cstring(elf.data, i, end)
        if i >= begin and name:
            go.setdefault(name, i - begin)
        i += len(name) + 1
    refs = {U32.unpack_from(elf.data, i)[0] for i in elf.name_offsets()}
    refs.update(value for tag, value in elf.dynamic() if tag == 1)
    pool = bytearray(b"\0")
    remap, repeated = {0: 0}, {}
    prev = last = stop = 0
    for offset in sorted(refs - {0}):
        name = elf.string(offset)
        if name in go:
            repeated[offset] = go[name]
        elif offset <= stop:  # preserve GNU ld's suffix sharing
            remap[offset] = last + offset - prev
        else:
            prev, last, stop = offset, len(pool), offset + len(name)
            remap[offset] = last
            pool += name + b"\0"
    pool += bytes(-len(pool) % PAGE)
    remap.update({k: v + len(pool) for k, v in repeated.items()})
    return begin, end, pool, remap, len(repeated)


def marker(data, strings, index, old, new):
    at = strings[OFF] + index
    require(data[at : at + len(old) + 1] == old + b"\0", "PC marker")
    data[at : at + len(ORIG) + 1] = new.ljust(len(ORIG) + 1, b"\0")


def write_headers(data, h, ph, sh):
    h[10] = len(ph)
    E.pack_into(data, 0, *h)
    for i, p in enumerate(ph):
        P.pack_into(data, h[5] + i * P.size, *p)
    for i, s in enumerate(sh):
        S.pack_into(data, h[6] + i * S.size, *s)


def verify(old, new):
    """Compare each reference after remapping, including linker and stack metadata."""
    require(new.header[4] == old.header[4], "entry point")
    require(
        new.ph[7][:2] == [LOAD, RO] and new.ph[4][:2] == new.ph[5][:2] == [LOAD, RO],
        "read-only aliases",
    )
    for i, j in zip_longest(old.name_offsets(), new.name_offsets()):
        before, after = (
            elf.string(U32.unpack_from(elf.data, k)[0])
            for elf, k in ((old, i), (new, j))
        )
        require(before == after, "symbol or version name")
    for a, b in zip_longest(
        SYM.iter_unpack(old.section(".dynsym")),
        SYM.iter_unpack(new.section(".dynsym")),
    ):
        require(a[1:] == b[1:], "symbol binding/definition")
    for (t, v), (t2, v2) in zip_longest(old.dynamic(), new.dynamic()):
        require(t == t2, "dynamic tag")
        if t == 1:
            require(old.string(v) == new.string(v2), "DT_NEEDED")
        elif t in POINTERS:
            require(v2 == new.sections[POINTERS[t]][ADDR], "dynamic pointer")
        elif t == 10:
            require(v2 == new.sections[".dynstr"][SIZE], "DT_STRSZ")
        else:
            require(v == v2, "dynamic value")
    for name, s in old.sections.items():
        if name in (
            ".dynstr",
            ".dynsym",
            ".dynamic",
            ".gnu.version_r",
            ".shstrtab",
            ".gopclntab",
        ):
            continue
        if name and s[STYPE] != 8:
            require(old.section(name) == new.section(name), name)
    # Also compare the complete mapped sections, including padding, across
    # the new segment split. Only dynamic address/strtab fields may change.
    for i in (3, 4, 5):
        p = old.ph[i]
        ranges = [(p[VA], p[VA] + p[FS])]
        if i == 5:
            d = old.sections[".dynamic"]
            ranges = [(p[VA], d[ADDR]), (d[ADDR] + d[SIZE], p[VA] + p[FS])]
        for a, b in ranges:
            require(
                old.mapped(a, b - a) == new.mapped(a, b - a), "changed program data"
            )
    require(
        new.section(MARKER.decode()) == S.pack(*old.sections[ORIG.decode()]),
        "lost PC marker",
    )


def fold(data):
    old = ELF(data)
    check_layout(old)
    begin, end, pool, remap, n = shared_names(old)
    h, ph, sh, secs = copy.deepcopy((old.header, old.ph, old.sh, old.sections))
    ds = secs[".dynstr"]
    pc = secs[ORIG.decode()]
    phplus = 2 * P.size
    moved = floor(ds[SIZE] - phplus - S.size)
    saved = moved - len(pool)
    require(saved > 0 and n > 0, "no shared names")
    alias_va = align(ph[5][VA] + ph[5][MS]) + PAGE
    size = len(pool) + end - begin
    header_end = ph[1][POFF]
    after = ds[OFF] + ds[SIZE]
    descriptor = ds[OFF] + phplus
    require(
        descriptor % 8 == 0 and descriptor + S.size <= after - moved,
        "descriptor placement",
    )

    b = bytearray(data)
    for i in old.name_offsets():
        U32.pack_into(b, i, remap[U32.unpack_from(data, i)[0]])
    pc_header = S.pack(*pc)
    out = (
        b[:header_end]
        + bytes(phplus)
        + b[header_end : ds[OFF]]
        + pc_header
        + bytes(after - moved - descriptor - S.size)
        + b[after:begin]
        + pool
        + b[begin:]
    )
    del b
    h[6] -= saved
    for i in (FS, MS):
        ph[0][i] += phplus
        ph[2][i] -= moved
    for i in (1, 7):
        for j in (POFF, VA, PA):
            ph[i][j] += phplus
    ph[3][POFF] -= moved
    ro = ph[4]
    extra = ro.copy()
    cut = begin - ro[POFF]
    extra[POFF] = begin - saved
    for j in (VA, PA):
        extra[j] += cut
    for j in (FS, MS):
        extra[j] -= cut
        ro[j] = cut
    ro[POFF] -= moved
    for i in (5, 6, 8, 9, 11):
        ph[i][POFF] -= saved
    alias = [LOAD, RO, begin - moved, alias_va, alias_va, size, size, PAGE]
    ph = ph[:5] + [extra, ph[5], alias] + ph[6:]
    for s in sh:
        if s is ds:
            s[ADDR : SIZE + 1] = alias_va, begin - moved, size
        elif s is pc:
            s[:] = [s[0], 1, 0, 0, descriptor, S.size, 0, 0, 8, 0]
        elif s[OFF] >= begin:
            s[OFF] -= saved
        elif s[OFF] >= after:
            if s[OFF] < old.ph[3][POFF]:
                s[ADDR] -= moved
            s[OFF] -= moved
        elif s[OFF] >= header_end:
            s[ADDR] += phplus
            s[OFF] += phplus
    marker(out, secs[".shstrtab"], pc[0], ORIG, MARKER)
    for i, (tag, value) in enumerate(old.dynamic()):
        if tag == 1:
            value = remap[value]
        elif tag in POINTERS:
            value = secs[POINTERS[tag]][ADDR]
        elif tag == 10:
            value = size
        D.pack_into(out, secs[".dynamic"][OFF] + i * D.size, tag, value)
    write_headers(out, h, ph, sh)
    verify(old, ELF(out))
    print(
        json.dumps(
            dict(
                original=len(data),
                final=len(out),
                saved_bytes=saved,
                shared_names=n,
                elf_pool_bytes=len(pool),
                dynamic_symbols=len(old.section(".dynsym")) // SYM.size,
                mapped_and_symbol_checks=True,
            )
        )
    )
    return out


def debug(data):
    elf = ELF(data)
    h, sh = elf.header, elf.sh
    s = elf.sections[MARKER.decode()]
    pc = list(S.unpack(elf.section(MARKER.decode())))
    require(
        pc[0] == s[0] and pc[STYPE] == 1 and pc[FLAGS] == 2 and pc[SIZE] < len(data),
        "saved PC header",
    )
    payload = elf.mapped(pc[ADDR], pc[SIZE])
    require(
        GO.unpack_from(payload)[:5] == (0xFFFFFFF1, 0, 0, 1, 8), "restored PC header"
    )
    # Offline tools read a regular non-allocated section. No extra PT_LOAD.
    pc[OFF] = align(h[6])
    pc[FLAGS] = 0
    s[:] = pc
    out = bytearray(data[: h[6]]) + bytes(pc[OFF] - h[6]) + payload
    out += bytes(-len(out) % 8)
    h[6] = len(out)
    out += bytes(len(sh) * S.size)
    marker(out, elf.sections[".shstrtab"], pc[0], MARKER, ORIG)
    write_headers(out, h, elf.ph, sh)
    require(ELF(out).section(ORIG.decode()) == payload, "debug copy")
    return out


def read_engine(path):
    with path.open("rb") as src:
        size = src.seek(-16, 2)
        magic, n, k = struct.unpack("<8sII", src.read(16))
        if magic != b"MLVSELF1":
            src.seek(0)
            return src.read()
        require(k == 256 and 0 < n <= 4096 and size >= n * k, "bundle footer")
        src.seek(size - n * k)
        for off, length, name in struct.iter_unpack("<QQ240s", src.read(n * k)):
            if name.rstrip(b"\0") == b"/@milvus/bin/milvus":
                require(
                    off % PAGE == 0 and off + length <= size - n * k, "embedded engine"
                )
                src.seek(off)
                return src.read(length)
        raise ValueError("missing Local engine")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("fold", "debug"))
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    out = (fold if args.mode == "fold" else debug)(read_engine(args.input))
    with args.output.open("xb") as stream:
        stream.write(out)
    if args.mode == "fold":
        args.output.chmod(0o755)


if __name__ == "__main__":
    main()
