#!/usr/bin/env python3
"""Audit amd64 ELF source paths and clean pinned image objects during assembly.

This is an offline transform of build inputs, not a source rebuild. Always check
the source archive against its trusted digest before use. It does not confer
redistribution rights. Neither logs nor the report emit matched source strings.
"""

import argparse
import collections
import hashlib
import json
import mmap
import tempfile
import os
from pathlib import Path
import re
import struct
import subprocess

# Explicit partial-prefix rules. Keep the complete tail of each source path,
# including any adjacent Rust slices. Unknown workstation paths are an error.
PRIVATE = re.compile(
    rb"/(?:home|root|Users|go/src|mnt(?=/[^/\x00]+/)|private/var/folders|[.]cache|[.]cargo|[.]rustup|[.]conan[\w-]*)/"
)
VENDOR = re.compile(rb"/(?:workspace|builddir)/")
SOURCE = re.compile(
    rb"/(?:home|Users|root|go/src)/(?:[a-zA-Z0-9._+~-]+/){0,24}?"
    rb"(?:[.]conan[\w-]*/p/b/[\w-]+/[bsp]/|registry/src/[\w.-]+/|git/checkouts/[\w.-]+/[a-f0-9]+/"
    rb"|core-[0-9a-f]{40}/|cmake-inputs/|source/cpp/|release/build/[\w-]+/out/)"
)
CACHE_LIB = re.compile(rb"/(?:home/[\w.-]+|root)/[.]conan[\w-]*/p/b/[\w-]+/[bsp]/lib")
ELF_SECTION = struct.Struct("<IIQQQQIIQQ")
DYNAMIC = struct.Struct("<QQ")
DT_NULL, DT_RPATH, DT_RUNPATH = 0, 15, 29
EVENT = re.compile(r"libevent_(?:core|extra|openssl|pthreads)-[\d.]+[.]so[.][\d.]+")
PROJECT = {"libmilvus_core.so", "libmilvus-storage.so", "libmilvus-common.so", "libknowhere.so"}
OUTPUT = re.compile(rb"/go/src/[\w./-]+/internal/core/output/lib(?:64)?")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sections(data):
    require(
        data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<H", data, 18)[0] == 62,
        "expected little-endian x86-64 ELF",
    )
    pos = struct.unpack_from("<Q", data, 40)[0]
    stride, count, index = struct.unpack_from("<HHH", data, 58)
    require(
        stride == ELF_SECTION.size and 0 < index < count and pos + count * stride <= len(data),
        "invalid ELF section table",
    )
    table = [ELF_SECTION.unpack_from(data, pos + stride * i) for i in range(count)]
    names = table[index]
    strings = data[names[4] : names[4] + names[5]]
    for item in table:
        if not item[5] or item[1] in (0, 8):
            continue
        name = strings[item[0] : strings.index(0, item[0])].decode("ascii")
        require(item[4] + item[5] <= len(data), "section outside ELF")
        yield name, item


def one(items, name):
    (item,) = [entry for label, entry in items if label == name]
    return item


def tags(data, dynamic):
    require(dynamic[1] == 6 and dynamic[9] == DYNAMIC.size, "invalid dynamic table")
    entries = []
    for pos in range(dynamic[4], dynamic[4] + dynamic[5], DYNAMIC.size):
        tag, value = DYNAMIC.unpack_from(data, pos)
        if tag == DT_NULL:
            return entries
        entries.append((tag, value))
    raise ValueError("missing DT_NULL")


def drop_cache_runpath(data, table, aliases):
    """Remove only recognized build roots. No insertion of new directories."""
    d = one(table, ".dynamic")
    s = one(table, ".dynstr")
    require(s[1] == 3 and s[2] == 2, "unexpected .dynstr")
    entries = tags(data, d)
    paths = [(i, tag, value) for i, (tag, value) in enumerate(entries) if tag in (DT_RPATH, DT_RUNPATH)]
    if not paths:
        return 0
    removed = 0
    for i, tag, offset in paths:
        require(0 < offset < s[5], "invalid dynamic string offset")
        start = s[4] + offset
        end = data.index(0, start, s[4] + s[5])
        path = data[start:end]
        if not PRIVATE.search(path):
            continue
        require(
            len(paths) == 1
            and tag == DT_RUNPATH
            and (PROJECT.intersection(aliases) or any(EVENT.fullmatch(n) for n in aliases)),
            "unrecognized dynamic search path",
        )
        components = path.split(b":")
        keep = [p for p in components if not CACHE_LIB.fullmatch(p) and not OUTPUT.fullmatch(p)]
        require(
            keep in ([], [b"$ORIGIN"], [b"/usr/lib"]) and len(keep) < len(components),
            "unexpected runtime search component",
        )
        require(data[start - 1] == 0, "overlapping dynamic string")
        sym = one(table, ".dynsym")
        require(sym[9] == 24, "unexpected ELF symbol format")
        for p in range(sym[4], sym[4] + sym[5], 24):
            index = struct.unpack_from("<I", data, p)[0]
            require(not offset <= index < end - s[4], "overlap with symbol name")
        if keep:
            # Keep existing system and object-relative directories, in order.
            # Unused bytes follow the first NUL and are not search components.
            new = b":".join(keep)
            data[start:end] = new.ljust(len(path), b"\0")
            require(data[start : data.index(0, start)] == new, "RUNPATH rewrite failed")
            removed += 1
            continue
        # Shift subsequent active tags; preserve the terminator and unused padding.
        first = d[4] + i * DYNAMIC.size
        stop = d[4] + len(entries) * DYNAMIC.size
        data[first:stop] = data[first + DYNAMIC.size : stop] + bytes(DYNAMIC.size)
        data[start:end] = bytes(end - start)
        require(tags(data, d) == entries[:i] + entries[i + 1 :], "other dynamic tags changed")
        removed += 1
    return removed


def transform(blob, aliases):
    table = list(sections(blob))
    if any(n.startswith("libsvs_runtime.so") for n in aliases):
        require(not PRIVATE.search(blob), "unexpected personal path in protected vendor object")
        return blob, 0, 0
    if not PRIVATE.search(blob):
        return blob, 0, 0
    data = bytearray(blob)
    dropped = drop_cache_runpath(data, table, aliases)
    count = 0
    for name, item in table:
        if name != ".rodata":
            continue
        require(item[1:3] == (1, 2), "expected read-only non-code data")
        for m in SOURCE.finditer(blob, item[4], item[4] + item[5]):
            # All source prefixes end with a slash. The padding stays within
            # that prefix and preserves the byte length, offsets and NUL layout.
            n = m.end() - m.start()
            require(n >= 5, "short prefix")
            data[m.start() : m.end()] = b"/src" + b"/" * (n - 4)
            count += 1
    require(len(blob) == len(data) and list(sections(data)) == table, "ELF layout changed")
    require(not PRIVATE.search(data), "unhandled private path")
    require(not VENDOR.search(data), "unreviewed vendor path")
    return data, count, dropped


def inspect(path, options):
    result = subprocess.run(
        ["readelf", "-W", *options, str(path)],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(os.environ, LC_ALL="C"),
    )
    return result.stdout


def compare_abi(src, dst, dropped):
    args = ["--dyn-syms", "--version-info", "--relocs", "--program-headers", "--section-headers"]

    def report_digest(path):
        with tempfile.TemporaryFile() as output:
            subprocess.run(
                ["readelf", "-W", *args, str(path)],
                check=True,
                stdout=output,
                env=dict(os.environ, LC_ALL="C"),
            )
            output.seek(0)
            digest = hashlib.sha256()
            for block in iter(lambda: output.read(1 << 20), b""):
                digest.update(block)
            return digest.digest()

    require(report_digest(src) == report_digest(dst), "symbol, version, relocation or layout changed")
    old, new = [inspect(p, ["--dynamic"]).splitlines() for p in (src, dst)]
    if dropped:
        # The readelf summary count changes by one. All remaining lines must match.
        old = [x for x in old if b"(RUNPATH)" not in x and not x.startswith(b"Dynamic section at")]
        new = [x for x in new if b"(RUNPATH)" not in x and not x.startswith(b"Dynamic section at")]
    require(old == new, "dependency or other dynamic entry changed")


def inventory(data):
    return {
        "bytes": len(data),
        "sha256": sha(data),
        "private_markers": len(PRIVATE.findall(data)),
        "vendor_source_markers": len(VENDOR.findall(data)),
    }


def validate_meta(kit):
    meta = json.loads((kit / "runtime.json").read_text())
    members = set(meta["order"])
    require(
        len(members) == len(meta["order"])
        and members == set(meta["files"].values())
        and meta["files"]["/@milvus/bin/milvus"] == "@engine",
        "invalid runtime index",
    )
    paths = list((kit / "files").iterdir())
    require(
        all(p.is_file() and not p.is_symlink() and re.fullmatch("[0-9a-f]{64}", p.name) for p in paths)
        and {p.name for p in paths} == members - {"@engine"},
        "invalid content-addressed file set",
    )
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    scan = commands.add_parser("scan", help="Read-only marker scan of expanded ELF or kit tree")
    scan.add_argument("input", type=Path)
    args = parser.parse_args()
    root = args.input
    require(root.exists() and not root.is_symlink(), "expected regular scan target")
    files = (
        [root]
        if root.is_file()
        else sorted(p for p in root.rglob("*") if p.is_file() and not p.is_symlink())
    )
    require(files, "no inputs")
    totals = collections.Counter()
    for f in files:
        if f.stat().st_size == 0:
            continue
        with f.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
            row = inventory(data)
            totals.update({k: v for k, v in row.items() if isinstance(v, int)})
    report = dict(totals, files=len(files))
    print(json.dumps(report, indent=2))
    if report.get("private_markers"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
