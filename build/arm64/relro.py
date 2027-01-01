"""Losslessly encode native ELF sections using only this build's ELF tables."""
import ctypes as C
import struct

import numpy as np

from layout import entries, sections


def _address(m, base, pos):
    # sh_addr need not equal sh_offset. Resolve it in the owning ELF.
    table = struct.unpack_from("<Q", m, base + 40)[0]
    stride, count = struct.unpack_from("<HH", m, base + 58)
    for i in range(count):
        addr, offset = struct.unpack_from("<QQ", m, base + table + i * stride + 16)
        if base + offset == pos:
            return addr
    return None


def _relative(m, pos, size, va, relocation, length):
    if va is None or va >= 1 << 32 or length % 24 or size % 8 or size < 16:
        return None
    # ELF64_Rela: r_offset, r_info, r_addend. The decoder applies only
    # R_AARCH64_RELATIVE, with zero symbol, to aligned and zeroed slots.
    rel = np.frombuffer(m, "<u8", length // 8, relocation).reshape(-1, 3)
    ptr, info, addend = rel.T
    keep = (info == 1027) & (ptr >= va) & (ptr < min(va + size, 1 << 32))
    offsets = ptr[keep] - va
    if not len(offsets) or np.any(offsets % 8):
        return None
    slots = offsets // 8
    data = np.frombuffer(m, "<u8", size // 8, pos).copy()
    if len(np.unique(slots)) != len(slots) or not np.array_equal(data[slots], addend[keep]):
        return None
    data[slots] = 0
    if np.any(data[:2] >= 1 << 32):
        return None
    # The two spare upper words signal the section VA and paired RELA row.
    data.view("<u4")[[1, 3]] = [va, relocation]
    return data.tobytes()


def _eh_header(m, pos, size, frame, length, lib):
    magic, delta, count = struct.unpack_from("<IiI", m, pos)
    if magic != 0x3B031B01 or size != 12 + 8 * count or pos + 4 + delta != frame:
        return None
    result = C.create_string_buffer(size - 12)
    if not lib.frame_index(m[frame : frame + length], length, result, size, frame - pos):
        return None
    if result.raw != m[pos + 12 : pos + size]:
        return None
    return m[pos : pos + 12] + bytes(size - 12)


def native_rows(m, plans, lib):
    """Optimize only intact, recognizable native rows. Otherwise use normal modes."""
    lib.frame_index.argtypes = (C.c_void_p, C.c_uint32, C.c_void_p, C.c_uint32, C.c_uint32)
    rows = {p: (n, t) for parts in plans.values() for p, n, t in parts}
    encoded = {}
    for base, (_, name) in entries(m).items():
        if name == "milvus" or m[base : base + 6] != b"\x7fELF\x02\x01":
            continue
        if struct.unpack_from("<H", m, base + 18)[0] != 183:  # EM_AARCH64
            continue
        parts = {s: (p, n) for p, n, s, _ in sections(m, base)
                 if p in rows and rows[p][0] == n}
        if ".eh_frame_hdr" in parts and ".eh_frame" in parts:
            p, n = parts[".eh_frame_hdr"]
            f, length = parts[".eh_frame"]
            if rows[p][1] == 22 and rows[f][1] == 23:
                data = _eh_header(m, p, n, f, length, lib)
                if data is not None:
                    encoded[p] = data, 39
        if ".data.rel.ro" in parts and ".rela.dyn" in parts:
            p, n = parts[".data.rel.ro"]
            r, length = parts[".rela.dyn"]
            if rows[p][1] == 24 and rows[r][1] == 21:
                data = _relative(m, p, n, _address(m, base, p), r, length)
                if data is not None:
                    buf = C.create_string_buffer(data, n)
                    assert lib.trans(buf, n, 32, 1)
                    encoded[p] = buf.raw, 32
                    assert lib.trans(buf, n, 32, 0) and buf.raw == data
        if ".gcc_except_table" in parts:
            p, n = parts[".gcc_except_table"]
            if rows[p][1] == 0:
                buf = C.create_string_buffer(m[p : p + n], n)
                assert lib.trans(buf, n, 60, 1)
                encoded[p] = buf.raw, 60
                assert lib.trans(buf, n, 60, 0) and buf.raw == m[p : p + n]
    return encoded
