from pathlib import Path
import numpy as np
def check(condition):
    if not condition:
        raise ValueError("incompatible Go layout or unexpected input")


def dyn_fields(func, pos, npc, nfd):
    # funcdata descriptors share stack maps and inline records. Code zero
    # means absent, high bit indicates a new offset encoded as signed delta.
    for j in range(8):
        d = np.where(nfd > j, func[pos + 11 + npc + j], 0xFFFFFFFF)
        good = d != 0xFFFFFFFF
        uniq, first, rev = np.unique(d[good], return_index=True, return_inverse=True)
        order = np.argsort(first)
        enc = np.argsort(order)[rev].astype("u4") + 1
        diff = delta(uniq[order])
        check(np.all((diff < 0x40000000) | (diff >= 0xC0000000)))
        enc[first[order]] = np.uint32(0x80000000) | (diff & 0x7FFFFFFF)
        z = np.zeros(len(nfd), dtype="u4")
        z[good] = enc
        yield z


def delta(a):
    return np.diff(a, prepend=np.uint32(0)).astype("u4")


def arrays(table,pct,nf,pcdata,rows,pad=0):
    fn=np.frombuffer(table,dtype="<u4")
    pct=np.frombuffer(pct,dtype="u1")
    pos = fn[1 : nf * 2 : 2] // 4
    npc = fn[pos + 7]
    nfd = fn[pos + 10] >> 24
    # The compiler emits inlTreeIndex after the two arg live/stack groups.
    order = [0, 1, 2, 3, 4, 6, 7, 5]
    fields = np.stack(
        [
            fn[pos + 4 + j] if j < 3 else np.where(npc > j - 3, fn[pos + 8 + j], 0)
            for j in order
        ],
        axis=1,
    )
    offsets = np.unique(fields)
    rank = np.searchsorted(offsets, fields).astype("u4")
    highest = np.maximum.accumulate(rank.ravel()).reshape(rank.shape)
    new = rank > np.r_[np.uint32(0), highest.ravel()[:-1]].reshape(rank.shape)
    check(np.array_equal(fields[new], offsets[1:]))
    typ = np.broadcast_to(order, rank.shape)
    owner = np.r_[8, typ[new]]
    stops = np.r_[offsets[1:], len(pct)]
    check(np.all(pct[stops - 1] == 0))
    # One value and one advance per pair, plus a trailing zero.
    arity = np.diff(np.r_[0, np.cumsum(pct < 128, dtype=np.int32)[stops - 1]])
    check(np.all(arity & 1))
    pairs = arity // 2
    size = np.zeros(len(offsets), dtype="u4")
    compact = bytearray(pcdata)
    for t in range(8):
        group = owner == t
        begin = rows[2 * t + 2][0] - rows[0][0]
        end = begin + rows[2 * t + 2][1]
        x = np.frombuffer(pcdata, dtype="u1", offset=begin, count=end - begin)
        widths = np.diff(np.r_[-1, np.flatnonzero(x < 128)])
        check(np.all(widths <= 3))
        # Decode unsigned varints to recover exact span without trusting
        # alignment. The last advance is always implied by the total span.
        starts = np.cumsum(widths) - widths
        shift = np.arange(len(x)) - np.repeat(starts, widths)
        vals = np.add.reduceat((x.astype("u4") & 127) << (7 * shift), starts)
        ix = np.cumsum(pairs[group])
        check(ix[-1] == len(vals))
        size[group] = np.add.reduceat(vals, ix - pairs[group])
        omitted = np.zeros(len(vals), bool)
        omitted[ix - 1] = True
        mask = np.repeat(omitted, widths)
        compact[begin:end] = x[~mask].tobytes() + bytes(int(mask.sum()))
    span = size[rank[:, 0]]
    step = np.diff(fn[: nf * 2 + 2 : 2])
    check(not np.any((size[rank] != span[:, None]) & (rank > 0)))
    key = size * 10 + owner
    perm = np.argsort(key, kind="stable")
    ids = np.arange(len(size))
    index = np.empty(len(size), dtype="u4")
    index[perm] = ids - np.maximum.accumulate(
        np.where(np.r_[True, np.diff(key[perm]) != 0], ids, 0)
    )
    refs = np.where(owner[rank] == typ, 0, (owner[rank] + 1) * 65536) + index[rank] + 2
    refs = np.where(new, 1, np.where(rank, refs, 0))
    cols = [
        span,
        step - 4 * span,
        delta(fn[pos + 1]),
        fn[pos + 2],
        fn[pos + 3],
        npc,
        delta(fn[pos + 8]),
        delta(fn[pos + 9]),
        fn[pos + 10] & 0xFFFFFF,
        nfd,
        *refs.T,
        *dyn_fields(fn, pos, npc, nfd),
    ]
    widths = [3, 1, 4, 4, 2, 1, 4, 4, 2, 1] + [3] * 8 + [4] * 8
    out = bytearray()
    for a, w in zip(cols, widths):
        check(np.max(a) < 1 << (8 * w))
        out += a.astype("<u4").view("u1").reshape(-1, 4)[:, :w].T.tobytes()

    tail = int(pos[-1])*4 + 8*((12+int(npc[-1])+int(nfd[-1]))//2)
    text = int(fn[nf*2])
    fc = (text+4095)//4096
    expected = len(table)-fc*20
    first = np.searchsorted(fn[:2*nf:2], np.arange(16)*256,side="right")-1
    bucket = table.rfind(bytes(4)+first.astype("u1").tobytes(),expected-64,expected+64)
    # The linker may omit the unused sub-buckets after the final PC.
    active=(text+255)//256
    need=(fc-1)*20+4+active-(fc-1)*16
    check(len(out)<=tail<bucket and text>256 and bucket+need<=len(table))
    check(not any(table[bucket+need:]))
    params=dict(NF=nf,FN=len(table),TAIL=tail,BUCKET=bucket,FC=fc,PCT=len(pct)+pad,PAD=pad,MAX_LEN=int(span.max()),UNIQUE=len(offsets)-1,TEXT=text)
    Path("src/dimensions.h").write_text("".join(f"#define GR_{k} {v}u\n" for k,v in params.items()))
    out.extend(bytes(tail-len(out)))
    out.extend(table[tail:bucket])
    out.extend(bytes(len(table)-len(out)))
    return bytes(out), bytes(compact)
