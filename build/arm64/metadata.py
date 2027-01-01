"""Compress duplicate CLI strings and predict Go line numbers inside the same binary."""
import ctypes as C
import numpy as np
import struct
from layout import entries,pctab

def share_cli(mm,src):
    n=len(src)
    base,size=next((p,z) for p,(z,name) in entries(mm).items() if name=="milvus")
    m=mm[base:base+size]
    i = np.zeros(n, dtype=np.uint32)
    lengths = np.zeros(n, dtype=np.uint32)
    scan = C.CDLL("./cli_match.so").scan
    scan.argtypes = (
        C.c_void_p,
        C.c_uint32,
        C.c_void_p,
        C.c_uint32,
        C.c_uint32,
        C.c_uint32,
        C.c_void_p,
        C.c_void_p,
    )
    assert scan(m[:], len(m), src, n, 8, 8, i.ctypes.data, lengths.ctypes.data)
    idx = np.where(lengths > 0)[0]


    idx, ref, length = idx, i[idx] + base, lengths[idx]


    def choose(threshold):
        out = []
        end = 0
        prev = None
        for k in np.flatnonzero(length >= threshold):
            pos = int(idx[k])
            start = int(ref[k])
            z = int(length[k])
            if pos < end:
                continue
            if prev:
                a, b, c = prev
                if pos >= a + c:
                    out.append(prev)
                    end = a + c
                    prev = None
                elif pos + z <= a + c + 6:
                    continue
            while (
                pos > end
                and start > n
                and pos + z > 0
                and mm[start - 1] == src[pos - 1]
                and z < 16384
            ):
                pos -= 1
                start -= 1
                z += 1
            if prev:
                a, b, c = prev
                if pos - a >= threshold:
                    out.append((a, b, pos - a))
                    end = pos
                elif z < c:
                    continue
            prev = (pos, start, z)
        if prev:
            out.append(prev)
        return out


    def pack(ops):
        literals = bytearray()
        pos = 0
        data = []
        last = 0
        for off, q, z in ops:
            assert off >= pos and q >= n and src[off : off + z] == mm[q : q + z]
            literals += src[pos:off]
            data.append((off - pos, (q - last) & 0xFFFFFFFF, z))
            last = q + z
            pos = off + z
        literals += src[pos:n]
        header = (
            struct.pack("<I", len(data))
            + np.array(data, dtype="<u4").view("u1").T.copy().tobytes()
        )
        b = header + literals
        assert len(b) <= n
        return bytes(b) + bytes(n - len(b)) + src[n:]


    def decode(raw):
        k = struct.unpack_from("<I", raw)[0]
        cols = (
            np.frombuffer(raw, dtype=np.uint8, offset=4, count=k * 12)
            .reshape(12, k)
            .T.copy()
            .view("<u4")
        )
        out = bytearray()
        pos = 4 + k * 12
        last = 0
        for op in cols:
            count, delta, size = map(int, op)
            out += raw[pos : pos + count]
            pos += count
            frm = (last + delta) & 0xFFFFFFFF
            assert frm >= n and frm + size <= len(mm)
            out += mm[frm : frm + size]
            last = frm + size
        need = n - len(out)
        out += raw[pos : pos + need]
        pos += need
        assert pos <= n and not any(raw[pos:n])
        return bytes(out) + raw[n:]


    data = pack(choose(16))
    assert decode(data)==src
    return data

def metadata(m,plans,pc):
    start,stop,nf=pc
    pos,fnlen,mode=plans["go-func",0][0]
    base,_,_=plans["go-pctab",0][0]
    assert pos==stop and 0<nf<fnlen//8 and mode==1000+nf and mode<1<<24
    table=m[pos:pos+fnlen]
    original=m[base:pos]
    size=len(original)
    head=start-base
    from funcs import arrays
    predict=C.CDLL("./pct.so").predict_line
    predict.argtypes=C.c_void_p,C.c_size_t,C.c_void_p,C.c_size_t,C.c_uint32,C.c_int
    buf=C.create_string_buffer(original,size)
    assert predict(C.byref(buf,head),size-head,table,fnlen,nf,1)
    # Zero terminates the last PC stream. Alignment bytes after this
    # terminator belong to no varint pair and are retained as a separate row.
    pad=size-len(original.rstrip(b"\0"))-1
    if not 0 <= pad < 8:
        raise ValueError("unexpected Go PC alignment")
    rows,value=pctab(buf.raw[:size-pad]+table,0,head,size-pad,nf)
    data,value=arrays(table,original[head:size-pad],nf,value,rows,pad)
    if pad:
        rows.append((size-pad,pad,0))
        value+=bytes(pad)
    result={"go-func":([(pos,fnlen,mode|(1<<24))],data)}
    result["go-pctab"]=([(base+p,n,mo) for p,n,mo in rows],value)
    assert predict(C.byref(buf,head),size-head,table,fnlen,nf,0) and buf.raw==original
    return result
