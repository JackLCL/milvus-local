"""Merge identical, immutable OpenBLAS CPU variants while preserving entry points."""

import re, json, struct, collections, subprocess as sp
from pathlib import Path as P

ref = P("ref/libmilvus-common.so")


def symtab(f):
    return {
        p[2]
        for l in sp.check_output(["nm", "-D", "--defined-only", f], text=True).splitlines()
        if len(p := l.split()) == 3 and p[1] == "T"
    }


visible = symtab(ref)
layout = P("ref/layout.map").read_text().split("\n.text ")[1].split("\n.")[0]
names = sorted(set(re.findall(r"libopenblas.a\(([^()]*?_[A-Z0-9]+\.[Sc]\.o)\)", layout)))
print(len(names))
allgroups = collections.defaultdict(list)
counts = collections.Counter()


def parse(path):
    buf = path.read_bytes()
    assert buf[:6] == b"\x7fELF\x02\x01"
    shoff = struct.unpack_from("<Q", buf, 40)[0]
    shsz, n, idx = struct.unpack_from("<3H", buf, 58)
    T = [struct.unpack_from("<IIQQQQIIQQ", buf, shoff + i * shsz) for i in range(n)]

    def sec(i):
        k = T[i]
        return buf[k[4] : k[4] + k[5]]

    def z(s, o):
        return s[o : s.index(0, o)].decode()

    labels = [z(sec(idx), k[0]) for k in T]
    syms = labels.index(".symtab")
    st = sec(T[syms][6])
    sig = []
    gl = []
    for i, k in enumerate(T):
        name = labels[i]
        if name in (".strtab", ".shstrtab", ".comment"):
            continue
        if k[2] & 1 and k[5]:
            counts["writable"] += 1
            return
        if i == syms:
            ss = []
            for j, v in enumerate(struct.iter_unpack("<IBBHQQ", sec(i))):
                nm = z(st, v[0])
                if v[1] == 4:
                    nm = "@file"
                if v[1] >> 4 and v[3]:
                    if (
                        v[1] != 0x12
                        or v[2] != 0
                        or labels[v[3]] != ".text"
                        or v[4] != 0
                        or nm not in visible
                    ):
                        return
                    gl.append((nm, j))
                    nm = "@entry"
                ss.append((nm, v[1:]))
            sig.append((name, k[1:4], k[6:], tuple(ss)))
        else:
            sig.append((name, k[1:4], k[6:], sec(i)))
    if len(gl) != 1:
        counts["multi"] += 1
        return
    nm, j = gl[0]
    for i, t in enumerate(T):
        if t[1] == 4:
            for offset, info, delta in struct.iter_unpack("<QQq", sec(i)):
                if info >> 32 == j:
                    counts["selfref"] += 1
                    return
        if t[1] == 9:
            counts["rel"] += 1
            return
    base, arch = nm.rsplit("_", 1)
    size = len(sec(labels.index(".text")))
    allgroups[(base, tuple(sig))].append((nm, size, path.name))
    return arch


arches = set()
for name in names:
    path = P("objects") / name
    arches.add(parse(path))
print(len(allgroups), sorted(x for x in arches if x), counts)


def emit(groups, name):
    f = P(name)
    f.mkdir(exist_ok=True)
    assembly = ['.section .note.GNU-stack,"",@progbits', ".text"]
    linker = ["SECTIONS {"]
    info = {}
    total = 0
    for i, g in enumerate(groups):
        orig, size, p0 = g[0]
        if len(g) <= 1 or size < 96:
            continue
        alias = "__ob_body_" + str(i)
        linker.append(f"HIDDEN({alias} = {orig});")
        assembly.append(f".hidden {alias}")
        for nm, n, src in g[1:]:
            assert nm != orig and size == n and nm not in info
            total += n
            info[nm] = dict(target=orig, bytes=n, object=src, reference=p0)
            assembly.extend(
                [
                    ".p2align 4",
                    f".globl {nm}",
                    f".type {nm}, @function",
                    nm + ":",
                    ".cfi_startproc",
                    "endbr64",
                    f"jmp {alias}",
                    ".cfi_endproc",
                    f".size {nm}, .-{nm}",
                ]
            )
    linker.append("} INSERT AFTER .text;")
    (f / "aliases.ld").write_text("\n".join(linker) + "\n")
    (f / "jumps.S").write_text("\n".join(assembly) + "\n")
    (f / "entries.json").write_text(json.dumps(info, indent=1))
    print("entries", len(info), "saved before overhead", total)


emit(allgroups.values(), "share")
