"""Use ELF string ordinals and local symbol order for a matching RELA section."""

import ctypes as C
import struct

import numpy as np

from layout import entries, sections


def _select_rela(m, rows, i, relocations, inverse):
    # Prefer the section whose nonzero symbols become most local in address order.
    # Some linkers already sort .rela.dyn by symbol number but not .rela.plt.
    best = None
    score = -1
    for delta, (p, n, mode) in enumerate(rows[i + 1 : i + 3], 1):
        if mode != 21 or (p, n) not in relocations or n % 24:
            break
        symbols = np.frombuffer(m, "<u4", n // 4, p).reshape(-1, 6)[:, 3]
        if np.any(symbols >= len(inverse)):
            return None
        ids = symbols[symbols != 0]

        def local(values):
            return int(np.count_nonzero(np.abs(np.diff(values.astype(np.int64))) <= 8))

        gain = local(inverse[ids]) - local(ids)
        if gain > score:
            best = delta, p, n
            score = gain
    return best


def _encode(array, mode, lib):
    raw = array.tobytes()
    buf = C.create_string_buffer(raw, len(raw))
    assert lib.trans(buf, len(raw), mode, 1)
    encoded = buf.raw
    assert lib.trans(buf, len(raw), mode, 0) and buf.raw == raw
    return encoded, mode


def native_symbols(m, plans, hashes, lib):
    """Only transform complete native ELF tables with exact, verified inverses."""
    lib.native_order.argtypes = lib.order_symbols.argtypes + (C.c_void_p,)
    pairs = {}
    for base, (_, name) in entries(m).items():
        if name == "milvus":
            continue
        parts = {key: (p, n) for p, n, key, _ in sections(m, base)}
        if ".dynsym" in parts:
            pairs[parts[".dynsym"]] = {parts.get(".rela.plt"), parts.get(".rela.dyn")}
    out = {}
    for (team, _), rows in plans.items():
        if team != "native-fields":
            continue
        for i, (p, n, mode) in enumerate(rows):
            if mode != 20 or p not in hashes or n < 65536 or (p, n) not in pairs:
                continue
            g, ng, sym, ns, t, nt = hashes[p]
            if ns != n or sym != p or ns % 24 or not nt or m[t + nt - 1]:
                continue
            nb, first, bloom, _ = struct.unpack_from("<4I", m, g)
            ds = np.frombuffer(m, "<u4", ns // 4, p).reshape(-1, 6).copy()
            if not 0 < first < len(ds) or ds[first:, 3].any() or np.any(ds[:, 0] >= nt):
                continue
            strings = m[t : t + nt]
            offsets = np.r_[
                0, 1 + np.flatnonzero(np.frombuffer(strings, "u1")[:-1] == 0)
            ]
            if len(offsets) > (ng - 16) // 4:
                continue
            # Store collision rank in st_value's unused upper half as in mode 30.
            buckets = np.frombuffer(m, "<u4", nb, g + 16 + 8 * bloom)
            starts = buckets[buckets != 0]
            lengths = np.diff(np.append(starts, len(ds))).astype(int)
            if not len(starts) or starts[0] != first or np.any(lengths <= 0):
                continue
            ds[first:, 3] = np.arange(first, len(ds)) - np.repeat(starts, lengths)
            order = np.arange(len(ds), dtype=np.uint32)
            order[first:] = np.argsort(ds[first:, 2], kind="stable") + first
            inverse = np.empty_like(order)
            inverse[order] = np.arange(len(ds))
            choice = _select_rela(m, rows, i, pairs[p, n], inverse)
            if choice is None:
                continue
            delta, r, rn = choice
            # A suffix address cannot be represented by a string ordinal.
            names = ds[:, 0]
            ids = np.searchsorted(offsets, names, side="right") - 1
            ds[:, 0] = np.where(offsets[ids] == names, ids, names | np.uint32(1 << 31))
            sorted_ds = ds[order]
            rela = np.frombuffer(m, "<u4", rn // 4, r).reshape(-1, 6).copy()
            rela[:, 3] = inverse[rela[:, 3]]
            out[p] = _encode(sorted_ds, 61 + delta, lib)
            out[r] = _encode(rela, 21, lib)
            # Run the actual inverse before trusting either transformed row.
            ranks = np.empty_like(order)
            h = C.create_string_buffer(m[g : g + 16], ng)
            assert lib.native_order(
                h, ng, sorted_ds.ctypes.data, n, strings, nt, ranks.ctypes.data
            )
            assert np.array_equal(ranks, order) and sorted_ds.tobytes() == m[p : p + n]
            rela[:, 3] = ranks[rela[:, 3]]
            assert rela.tobytes() == m[r : r + rn]
    return out
