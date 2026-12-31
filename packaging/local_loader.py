"""Select the private glibc loader when building the Linux amd64 executable."""
import hashlib
import os
from pathlib import Path
import re
import struct

LOADER_SHA256 = "aff26b9dee914daaa5f80310dff28cbc6ed314e4798626af2d345022c111cb0c"


def loader_bytes(kit, key):
    if key != LOADER_SHA256:
        raise ValueError("Unknown native kit loader, review the pinned source and ABI")
    path = os.getenv("MILVUS_LOCAL_RTLD")
    pin = os.getenv("MILVUS_LOCAL_RTLD_SHA256")
    if path is None and pin is None:
        path, pin = kit / "files" / key, key
    elif not path or not pin or not re.fullmatch("[a-f0-9]{64}", pin):
        raise ValueError("Set MILVUS_LOCAL_RTLD and MILVUS_LOCAL_RTLD_SHA256 together")
    path = Path(path)
    if not path.is_absolute() or not path.is_file() or path.is_symlink():
        raise ValueError("Expected an absolute path to a regular, non-symlink loader")
    with path.open("rb") as src:
        image = src.read((1 << 20) + 1)
    if not 64 <= len(image) <= 1 << 20 or hashlib.sha256(image).hexdigest() != pin:
        raise ValueError("Wrong loader length or SHA-256")
    if image[:7] != b"\x7fELF\x02\x01\x01" or struct.unpack_from("<HH", image, 16) != (3, 62):
        raise ValueError("Expected an ELF64 little-endian x86-64 shared object")
    # The caller writes these exact bytes and embeds this digest in the Go CLI.
    # Never modify the content-addressed native kit or trust a runtime override.
    return image, pin
