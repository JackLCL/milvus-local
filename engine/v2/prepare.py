"""Apply the opt-in Local idle paths to a clean, pinned engine snapshot."""

import json
from pathlib import Path
import shutil
import subprocess


HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1] / ".cache/engine-v2/core"


def apply(dest, change):
    with (HERE / change).open() as source:
        subprocess.run(
            ["patch", "--forward", "--batch", "--fuzz=0", "-p1"],
            cwd=dest,
            stdin=source,
            check=True,
        )


def prepare():
    if CORE.is_symlink() or CORE.parent.is_symlink() or Path.cwd() != CORE:
        raise SystemExit("Only run within the exported Local v2 engine")
    module = "github.com/panjf2000/ants/v2"
    version = "v2.11.3"
    meta = json.loads(
        subprocess.check_output(["go", "mod", "download", "-json", module])
    )
    if (
        meta["Version"] != version
        or meta["Sum"] != "h1:AfI0ngBoXJmYOpDh9m516vjqoUu2sLrIVgppI9TZVpg="
    ):
        raise SystemExit("Review the worker clock patch before updating ants")
    etcd = json.loads(
        subprocess.check_output(
            ["go", "mod", "download", "-json", "go.etcd.io/etcd/server/v3"]
        )
    )
    if (
        etcd["Version"] != "v3.5.33"
        or etcd["Sum"] != "h1:8zTUdTDKckuzOfvfsqkyV2ccjLPWirwuY7+d7xXLnD4="
    ):
        raise SystemExit("Review the Local WAL rotation tests before changing etcd")
    shutil.copytree(meta["Dir"], ".ants")
    subprocess.run(["chmod", "-R", "u+w", ".ants"], check=True)
    apply(".ants", "worker-clock.patch")
    apply(".ants", "worker-release.patch")
    # Upstream's release tests signal Wait before the last t.Log. Join the
    # logging as well, without changing the exercised code or assertions.
    apply(".ants", "worker-test-join.patch")
    apply(".woodpecker", "wal.patch")
    apply(".woodpecker", "wal-buffer.patch")
    apply(".", "runtime.patch")
    apply(".", "ready.patch")
    apply(".", "drain.patch")
    apply(".", "insert.patch")
    apply(".", "handoff.patch")
    apply(".", "space.patch")
    apply(".", "ingress.patch")
    apply(".", "dense.patch")
    apply(".", "closing.patch")
    apply(".", "load.patch")
    apply(".", "presence.patch")
    apply(".", "request.patch")
    apply(".", "channels.patch")
    apply(".", "target.patch")
    apply(".", "loopidle.patch")
    apply(".", "physical.patch")
    apply(".", "physical-test-host.patch")
    # The upstream test leaves a process-wide metrics callback using t
    # after the test has returned. Keep the assertions and unregister it.
    apply(".", "listener-test-cleanup.patch")
    tests = {
        "pool": ".ants",
        "drain": "internal/streamingcoord/client/assignment",
        "handoff": "internal/localhandoff",
        "metadata": "internal/localwal",
        "ingress": "internal/localdrain",
        "insert": "internal/proxy/channelmgr",
        "column": "internal/storage",
        "dense": "internal/storage",
        "closing": "internal/streamingnode/server",
        "load": "internal/querycoordv2/meta",
        "presence": "pkg/config",
        "request": "internal/distributed/proxy/httpserver",
        "channels": "internal/streamingnode/server/walmanager",
        "target": "pkg/util/retry",
        "physical": "pkg/util/hardware",
        "defaults": "pkg/util/paramtable",
        "memory": "pkg/util/hardware",
        "yaml": "pkg/config",
        "wake": ".woodpecker/server/storage/objectstorage",
        "block": ".woodpecker/server/storage/objectstorage",
        "ready": "internal/streamingnode/server/wal/interceptors",
    }
    shutil.copyfile(HERE / "insert.go.in", CORE / tests["insert"] / "local_insert.go")
    shutil.copyfile(HERE / "dense.go.in", CORE / tests["dense"] / "local_dense.go")
    for name in ("load", "presence", "request", "physical", "target"):
        shutil.copyfile(HERE / f"{name}.go.in", CORE / tests[name] / f"local_{name}.go")
    for name in ("handoff", "metadata", "ingress"):
        dest = CORE / tests[name]
        dest.mkdir()
        shutil.copyfile(HERE / f"{name}.go.in", dest / f"local_{name}.go")
    for name, path in tests.items():
        shutil.copyfile(
            HERE / f"{name}_test.go.in", CORE / path / f"local_{name}_test.go"
        )
    subprocess.run(
        ["go", "mod", "edit", f"-replace={module}@{version}=./.ants"], check=True
    )


if __name__ == "__main__":
    prepare()
    apply(".", "idle.patch")
