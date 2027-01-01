"""Fingerprint each prepared dependency independently of timestamps."""

import hashlib
from pathlib import Path


def tree(root):
    h = hashlib.sha256()
    count = 0
    for item in sorted(root.rglob("*")):
        name = item.relative_to(root).as_posix()
        if name in ("conaninfo.txt", "conanmanifest.txt"):
            continue
        if item.is_symlink():
            import os

            value = "link " + os.readlink(item)
        elif item.is_file():
            digest = hashlib.sha256()
            with item.open("rb") as f:
                for data in iter(lambda: f.read(1 << 20), b""):
                    digest.update(data)
            value = "file " + digest.hexdigest()
        else:
            continue
        count += 1
        h.update((name + "\0" + value + "\n").encode())
    return {"files": count, "sha256": h.hexdigest()}
