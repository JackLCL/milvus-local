"""Lossless transport for the two pinned dictionaries."""
import struct

def words(raw):
    # Two pinned dictionaries, derived from the original .rodata alone.
    at = 0
    p = 1143816
    q = 12532125
    r = 17603968
    big = raw[at + p : at + p + 8583143]
    b = raw[at : at + 20294528]
    bl = big.splitlines()
    s = b[q:r].splitlines()
    extra = s.pop(76265) + b"\n"
    allwords = set(s)
    assert [w for w in bl if w in allwords] == s
    words = bytearray()
    freq = bytearray()
    tag = bytearray()
    lens = bytearray()
    mask = bytearray()
    prev = ""
    for row in bl:
        w, n, t = row.decode().split(" ")
        j = 0
        while j < min(len(w), len(prev)) and w[j] == prev[j]:
            j += 1
        assert j < 16 and len(w) - j < 16
        lens.append(j * 16 + len(w) - j)
        words.extend(w[j:].encode("utf-16-le"))
        freq.extend(n.encode() + b" ")
        tag.extend(t.encode() + b" ")
        prev = w
        mask.append(row in allwords)
    h = struct.pack(
        "<10I",
        p,
        len(big),
        q,
        r - q,
        len(bl),
        len(words),
        len(freq),
        len(tag),
        76265,
        len(extra),
    )
    z = h + extra + mask + lens + freq + tag + words
    assert len(z) < r - q + len(big)
    z += bytes(r - q + len(big) - len(z))
    new = (
        raw[: at + p]
        + z[: len(big)]
        + b[p + len(big) : q]
        + z[len(big) :]
        + raw[at + r :]
    )
    assert len(new) == len(raw)
    return new
