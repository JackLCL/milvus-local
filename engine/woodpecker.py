"""Prepare the pinned embedded WAL in the throwaway Local engine snapshot."""

import json
from pathlib import Path
import shutil
import subprocess

src = Path(__file__).resolve().parent
module = "github.com/zilliztech/woodpecker"
version = "v0.1.50"
meta = json.loads(subprocess.check_output(["go", "mod", "download", "-json", module]))
if (
    meta["Version"] != version
    or meta["Sum"] != "h1:4uITN8NY0Vja1TV9AqNacUfs0RNozP/oDOc7cSXVcjk="
):
    raise SystemExit("Review the Local idle writer patch before upgrading Woodpecker")

# Go forbids overlays on GOMODCACHE. Work only under the freshly exported core.
target = Path(".woodpecker")
shutil.copytree(meta["Dir"], target)
subprocess.run(["chmod", "-R", "u+w", target], check=True)
with (src / "woodpecker.patch").open() as patch:
    subprocess.run(
        ["patch", "--batch", "--fuzz=0", "-p1"], cwd=target, stdin=patch, check=True
    )
shutil.copyfile(
    src / "idle_test.go.in", target / "server/storage/objectstorage/local_idle_test.go"
)
subprocess.run(
    ["go", "mod", "edit", f"-replace={module}@{version}=./.woodpecker"], check=True
)
