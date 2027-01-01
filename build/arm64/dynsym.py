"""Predict sorted Go ELF symbols from this file's dynamic strings and Go PC table."""
import ctypes as C
import struct

import numpy as np


def encode_symbols(m, desc, pc, raw, lib):
    g, ng, s, ns, t, nt = desc
    _, pos, nf = pc
    if not nf or nf * 8 > ng - 16 or not nt or nt > (32 << 20) or m[t+nt-1]:
        return raw, 30

    # Invert just the byte transpose from mode 30. Columns 0 and 2 are deltas.
    a = np.frombuffer(raw, 'u1').reshape(24, -1).T.copy().view('<u4')
    if a[:, 5].any():
        return raw, 30
    names = m[t:t+nt]
    beginnings = np.r_[0, np.flatnonzero(np.frombuffer(names, 'u1')[:-1] == 0) + 1]
    if len(beginnings) * 4 > ng - 16:
        return raw, 30
    off = a[:, 0].cumsum(dtype='<u4')
    rank = np.searchsorted(beginnings, off, side='right') - 1
    # ELF string suffixes do not have a separate ordinal.
    a[:, 0] = np.where(beginnings[rank] == off, rank, off | 0x80000000)

    functions = m[pos:pos+8*nf]
    ft = np.frombuffer(functions, '<u4')[::2]
    addr = a[:, 2].cumsum(dtype='<u4')
    first = struct.unpack_from('<I', m, g+4)[0]
    # PIE's Go textStart can be zero. Infer the most common relocation in
    # a prefix and use it only for prediction, never for reconstruction.
    sample = addr[first:]
    sample = sample[sample != 0][:64]
    if not len(sample):
        return raw, 30
    base, freq = np.unique(sample[:, None] - ft[None, :64], return_counts=True)
    target = ft + base[freq.argmax()]
    index = np.searchsorted(addr[first:], target) + first
    chosen = np.flatnonzero(index < len(addr))
    chosen = chosen[addr[index[chosen]] == target[chosen]]
    j = index[chosen]
    if not len(j) or (np.diff(j) <= 0).any():
        return raw, 30
    # Store function-index steps in the all-zero high bits of st_size.
    a[j, 5] = np.diff(chosen, prepend=-1)
    d = np.diff(ft)
    a[j, 2] -= np.r_[np.uint32(0), d][chosen]
    a[j, 4] -= np.r_[d, np.uint32(0)][chosen]
    encoded = a.view('u1').T.tobytes()

    # Exercise exactly the same inverse as the installer before emitting.
    lib.restore_dynsym.argtypes = (C.c_void_p, C.c_size_t) * 3 + (C.c_void_p, C.c_uint32)
    h = C.create_string_buffer(m[g:g+16], ng)
    buf = C.create_string_buffer(encoded, ns)
    assert lib.trans(buf, ns, 59, 0)
    assert lib.restore_dynsym(h, ng, buf, ns, names, nt, functions, nf)
    assert lib.order_symbols(h, ng, buf, ns, names, nt)
    assert buf.raw == m[s:s+ns]
    assert lib.rebuild(h, ng, buf, ns, names, nt) and h.raw == m[g:g+ng]
    return encoded, 59
