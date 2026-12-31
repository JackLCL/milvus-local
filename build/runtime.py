"""Verify the pinned shared libraries and materialize their linker aliases."""
from pathlib import Path
import hashlib
import json
import os

root = Path(__file__).resolve().parents[1]
kit = root / ".cache/kit"
meta = json.loads((kit / "runtime.json").read_text())
assert len(meta["order"]) == len(set(meta["order"])) == 90
assert meta["files"]["/@milvus/bin/milvus"] == "@engine"
for key in meta["order"]:
    if key != "@engine":
        assert hashlib.sha256((kit / "files" / key).read_bytes()).hexdigest() == key
for path, key in meta["files"].items():
    if path.startswith("/@milvus/lib/"):
        alias = kit / "lib" / Path(path).name
        alias.parent.mkdir(exist_ok=True)
        os.symlink("../files/" + key, alias)
