"""Move only whole read-only Lingua pages to a separately verified resource.

This is a *build* transform for one exact Milvus binary. No instruction bytes,
symbol values, unwind data, Rust slice pointers or model bytes are rewritten.
Fail closed on a new version. See README.md for the region provenance.
"""

import hashlib
from pathlib import Path
import struct
import sys

CORE = "41e8cf0a9d8f4be866282966b081f7bdd5556ad4962579cda00f11afc8e23fd6"
MODEL = "528281446dd2eda498bde3448b7c0a6badf05551e1b8cdb23625d40733c76ef3"
START, END = 70860800, 164089856
SIZE = END - START
PH = struct.Struct("<IIQQQQQQ")
SH = struct.Struct("<IIQQQQIIQQ")


def require(test):
    if not test:
        raise ValueError("Unexpected Milvus 3.0.8 amd64 CPU library layout")


def split(src, dest):
    data = src.read_bytes()
    require(hashlib.sha256(data).hexdigest() == CORE)
    model = data[START:END]
    require(hashlib.sha256(model).hexdigest() == MODEL)
    buf = bytearray(data[:START] + data[END:])
    shoff = struct.unpack_from("<Q", data, 40)[0]
    phlen, np, shlen, ns = struct.unpack_from("<4H", data, 54)
    require(
        (phlen, np, shlen) == (PH.size, 10, SH.size) and shoff + ns * shlen == len(data)
    )
    ph = [list(PH.unpack_from(data, 64 + i * phlen)) for i in range(np)]
    # Borrow PT_NOTE's slot; .note.gnu.build-id stays available to ELF tools.
    # The first half of the R-only segment ends in a page-aligned zero-fill
    # reserve, the second half keeps its original virtual addresses.
    require([p[0] for p in ph[:6]] == [1, 1, 1, 1, 2, 4])
    ph.pop(5)
    left = ph[2]
    right = left[:]
    require(left[1] == 4 and left[2] == left[3] == left[4] and left[7] == 4096)
    left[5], left[6] = START - left[2], END - left[2]
    right[5] = right[6] = right[2] + right[5] - END
    right[2:5] = [END] * 3
    ph.insert(3, right)
    for i, p in enumerate(ph):
        if p[2] >= END:
            p[2] -= SIZE
        PH.pack_into(buf, 64 + i * phlen, *p)
    # Preserve all original section indices. Describe the file-backed tail
    # separately, plus an SHT_NOBITS section for the reserved model range.
    sections = [list(SH.unpack_from(data, shoff + i * shlen)) for i in range(ns)]
    ro = sections[14]
    require(ro[1:5] == [1, 2, left[2], left[2]] and ro[4] + ro[5] > END)
    tail = ro[:]
    tail[5] -= END - ro[4]
    tail[3] = tail[4] = END
    ro[5] = left[5]
    sections += [tail, [0, 8, 2, START, START, SIZE, 0, 0, 4096, 0]]
    struct.pack_into("<Q", buf, 40, shoff - SIZE)
    struct.pack_into("<H", buf, 60, len(sections))
    del buf[shoff - SIZE :]
    for s in sections:
        if s[4] >= END:
            s[4] -= SIZE
        buf += SH.pack(*s)
    # The untouched model resource restores the precise original read-only data.
    require(
        buf[left[2] : START] + model + buf[START : START + right[5]]
        == data[left[2] : END + right[5]]
    )
    dest.mkdir(exist_ok=True, parents=True)
    (dest / "libmilvus_core.so").write_bytes(buf)
    (dest / "lingua-3.0.8-amd64.bin").write_bytes(model)


if __name__ == "__main__":
    split(Path(sys.argv[1]), Path(sys.argv[2]))
