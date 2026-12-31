"""Validate both artifacts and create isolated, disposable fixture directories."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys

if not __debug__:
    raise RuntimeError("Assertions must be enabled")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / ".cache" / "accept"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_text())


def sources():
    contract = load(HERE / "contract.json")
    assert (ROOT / "core.lock").read_text().strip() == contract["pin"]["core"]
    # A source tarball has no Git history. Compare probe inputs with the
    # locked blobs, allowing the repository's precise HTTP decoder overlay.
    result = {}
    for name, expected in contract["source_files"].items():
        actual = digest(ROOT / ".cache/engine-v2/core" / name)
        if name == "internal/distributed/proxy/httpserver/handler_v2.go":
            assert actual in (expected, contract["patched_http_v2"]), name
        else:
            assert actual == expected, name
        result[name] = actual
    return result


def inputs():
    binary, package = ROOT / "out/milvus", ROOT / "out/milvus.run"
    manifest = load(binary.with_name("manifest.json"))
    release = load(package.with_name("release.json"))
    assert manifest["core"] == (ROOT / "core.lock").read_text().strip()
    assert os.access(binary, os.X_OK) and os.access(package, os.X_OK)
    assert digest(binary) == manifest["sha256"] == release["engine"]
    assert binary.stat().st_size == manifest["bytes"] == release["raw"]
    assert (
        digest(package) == release["sha256"]
        and package.stat().st_size == release["bytes"]
    )
    # Child stages inherit the identity selected before the first test.
    assert os.environ.get("C2_SHA", release["engine"]) == release["engine"]
    assert os.environ.get("C2_PACKAGE", release["sha256"]) == release["sha256"]
    return dict(
        engine=release["engine"],
        release=release["sha256"],
        core=manifest["core"],
        bytes=release["bytes"],
        extracted=release["raw"],
    )


def stage(workspace):
    pins = inputs()
    assert workspace.parent == WORK and not any(workspace.iterdir())
    # Keep fixture output away from source files. All external symlinks lead
    # to read-only inputs. No old workspace or generated driver is consulted.
    idle = workspace / "tests/fixtures/idle"
    shutil.copytree(
        ROOT / "tests/fixtures",
        idle.parent,
        ignore=shutil.ignore_patterns("__pycache__", "run-*", "*.log", "*.jsonl"),
    )
    for dep in (
        "benchmark",
        "tests/sdk",
        "tests/backup",
        "out",
        "migration",
        ".cache/testsdk",
        ".cache/backup-tool",
    ):
        src, dst = ROOT / dep, workspace / dep
        assert src.is_dir(), dep
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)
    (workspace / "tests/lingua.py").symlink_to(ROOT / "tests/lingua.py")
    (idle / "qa").mkdir()
    (idle / "qa/milvus").symlink_to(ROOT / "out/milvus")
    (idle / ".venv").symlink_to(ROOT / ".cache/testsdk/venv")
    (idle / "verified.json").write_text(json.dumps(pins))
    for name in ("runs", "temp"):
        (idle / "capacity" / name).mkdir()
    print(idle)


def audit(out):
    pins = inputs()
    if os.environ["C2_PROFILE"] == "full":
        for test in ("cert", "ack", "fault"):
            first = json.loads((out / (test + ".jsonl")).read_text().splitlines()[0])
            assert first["phase"] == "init" and first["engine"] == pins["engine"]
            assert first["package"] == pins["release"]
    migration = json.loads((out / "migration.jsonl").read_text().splitlines()[0])
    assert (
        migration["phase"] == "source_check" and migration["sha256"] == pins["engine"]
    )
    assert migration["source_bytes"] == pins["extracted"]
    events = [json.loads(s) for s in (out / "restart.jsonl").read_text().splitlines()]
    assert events[-1]["complete"] and events[-1]["path"] == ["qa"] * 3
    assert [e["start"] for e in events if "start" in e] == ["qa"] * 3
    (out / "artifacts.json").write_text(json.dumps(pins, indent=2) + "\n")


def cleanup(workspace):
    assert workspace.parent == WORK and re.fullmatch(
        r"guards\.[a-zA-Z0-9]{8}", workspace.name
    )
    assert (
        workspace.stat().st_uid == os.getuid() and not workspace.stat().st_mode & 0o077
    )
    assert (workspace / "tests/fixtures/idle").is_dir()
    for current, _, files in os.walk(workspace, followlinks=False):
        assert "active-project" not in files and not Path(current).is_mount()
    shutil.rmtree(workspace)


if __name__ == "__main__":
    if sys.argv[1:] == ["pins"]:
        pins = inputs()
        print(pins["engine"], pins["release"])
    elif sys.argv[1] == "identity":
        profile = os.environ["C2_PROFILE"]
        assert profile in ("core", "full")
        result = dict(inputs(), profile=profile, sources=sources())
        with (Path(sys.argv[2]) / "identity.json").open("x") as f:
            print(json.dumps(result, sort_keys=True, indent=2), file=f)
    else:
        op, path = sys.argv[1:]
        {"stage": stage, "audit": audit, "cleanup": cleanup}[op](
            Path(path).resolve(strict=True)
        )
