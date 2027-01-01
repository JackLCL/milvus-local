"""Create an official Milvus Backup archive from the running Local instance."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / ".cache/backup-tool/milvus-backup"
TOOL_SHA = "272c42d4098a83fb6f77bb8d00c586ba1e9d5565a42be285229114c1b1be1677"
HOST = "127.0.0.1"
BUCKET = "milvus-local"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(temp, config, *args):
    # JSON is valid YAML. Keep credential-bearing config and CLI logs private.
    file = temp / "backup.yaml"
    file.write_text(json.dumps(config))
    env = {
        "HOME": str(temp),
        "PATH": "/usr/bin:/bin",
        "TMPDIR": str(temp),
        "GOMAXPROCS": "2",
    }
    with (temp / "output").open("wb") as out:
        p = subprocess.run(
            [TOOL, "--config", file, *args], cwd=temp, env=env, stdout=out, stderr=out
        )
    require(
        p.returncode == 0,
        f"milvus-backup {args[0]} failed (exit {p.returncode}). No completed archive published.",
    )


def export_objects(store, name, destination):
    prefix = f"backup/{name}/"
    for obj in store.list_objects(BUCKET, prefix=prefix, recursive=True):
        key = obj.object_name
        rel = key.removeprefix(prefix)
        require(
            key.startswith(prefix)
            and all(p not in ("", ".", "..") for p in rel.split("/")),
            "Unexpected object key",
        )
        path = destination / name / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        store.fget_object(BUCKET, key, str(path))
        require(path.stat().st_size == obj.size, "Incomplete download")
        # Verify the second read against the file without relying on multipart ETags.
        remote = store.get_object(BUCKET, key)
        try:
            sha = hashlib.sha256()
            for chunk in remote.stream(1 << 20):
                sha.update(chunk)
            require(sha.hexdigest() == digest(path), "Object changed during copy")
        finally:
            remote.close()
            remote.release_conn()


def backup(home, output, fmt, collection_filter=None):
    require(
        TOOL.is_file() and digest(TOOL) == TOOL_SHA,
        "Run bash tests/backup/prepare.sh for the pinned Linux amd64 tool",
    )
    require(not output.exists(), "Choose a new output directory")
    require(
        home not in output.parents, "Choose a backup destination outside the instance"
    )
    # The single-file installer keeps the CLI outside the instance directory.
    cli = home / "current/milvus"
    if not cli.is_file():
        bindir = os.environ.get("MILVUS_LOCAL_BIN_DIR") or Path.home() / ".local/bin"
        cli = Path(bindir) / "milvus"
    require(
        cli.is_absolute() and cli.is_file(),
        "Set MILVUS_LOCAL_BIN_DIR to the installed CLI directory",
    )
    status = json.loads(
        subprocess.check_output(
            [cli, "status", "--json"],
            env=dict(os.environ, MILVUS_LOCAL_HOME=str(home)),
            timeout=20,
        )
    )
    settings = json.loads((home / "data/instance.json").read_text())
    proc = json.loads((home / "run/process.json").read_text())
    require(
        status["ready"]
        and status["version"] == "3.0.8"
        and status["pid"] == proc["pid"]
        and status["uri"] == f"http://{HOST}:{settings['port']}",
        "Start Local 3.0.8 first",
    )
    require(
        not settings.get("require_auth") and not proc.get("require_auth"),
        "This helper does not support authenticated Local instances",
    )
    key, secret = settings["access_key"], settings["secret_key"]
    port = settings["s3_port"]
    storage = dict(
        provider="minio",
        address=HOST,
        port=port,
        region="us-east-1",
        useSSL=False,
        bucketName=BUCKET,
        rootPath="files",
        auth=dict(type="static", accessKeyID=key, secretAccessKey=secret),
    )
    name = "local_" + secrets.token_hex(12)
    if fmt == "snapshot":
        from minio import Minio

        store = Minio(
            f"{HOST}:{port}",
            access_key=key,
            secret_key=secret,
            secure=False,
            region="us-east-1",
        )
    # Reserve the directory atomically. An interrupted run has no receipt.
    output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory() as private:
        temp = Path(private)
        dest = (
            dict(storage, rootPath="backup")
            if fmt == "snapshot"
            else dict(provider="local", rootPath=str(output))
        )
        config = dict(
            configVersion="v2",
            milvus=dict(
                grpc=dict(address=HOST, port=settings["port"]),
                storage=storage,
                management=dict(endpoint=f"http://{HOST}:{proc['metrics_port']}"),
            ),
            backup=dict(storage=dest, pauseGC=True),
            transfer=dict(mode="auto", concurrency=4),
            log=dict(level="warn", console=True, file=dict(path="")),
        )
        flags = ["--filter", collection_filter] if collection_filter else []
        print("Creating", fmt, name, flush=True, file=sys.stderr)
        run(temp, config, "create", "-n", name, "--format", fmt, *flags)
        run(temp, config, "get", "-n", name)
        preferred = name
        if fmt == "snapshot":
            export_objects(store, name, output)
        else:
            preferred = name + "_folded"
            run(temp, config, "l0compact", "-n", name, "-o", preferred)
        config["backup"]["storage"] = dict(provider="local", rootPath=str(output))
        run(temp, config, "get", "-n", preferred)
    meta = json.loads((output / preferred / "meta/full_meta.json").read_text())
    require(
        meta["name"] == preferred
        and meta.get("format", "binlog") == fmt
        and meta.get("collection_backups"),
        "Missing collection backup metadata",
    )
    hashes = {
        str(p.relative_to(output)): digest(p)
        for p in sorted(output.rglob("*"))
        if p.is_file()
    }
    result = dict(
        name=preferred,
        original=name,
        format=fmt,
        collections=len(meta["collection_backups"]),
        files=len(hashes),
    )
    with (output / "receipt.json").open("x") as file:
        json.dump(dict(result, sha256=hashes), file, indent=2)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory outside Local")
    parser.add_argument("--format", choices=["snapshot", "binlog"], default="snapshot")
    parser.add_argument(
        "--filter", help="official --filter expression (defaults to all collections)"
    )
    args = parser.parse_args()
    os.umask(0o077)
    home = Path(os.getenv("MILVUS_LOCAL_HOME", Path.home() / ".milvus")).resolve()
    try:
        print(
            json.dumps(
                backup(home, args.destination.resolve(), args.format, args.filter)
            )
        )
    except Exception as e:
        print(
            str(e)
            if type(e) is RuntimeError
            else f"Backup stopped ({type(e).__name__}); check installation, service and output directory",
            file=sys.stderr,
        )
        sys.exit(1)
