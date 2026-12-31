"""Check imported C2 test evidence offline. Never execute commands or fetch URLs."""

from __future__ import annotations

import hashlib
import ipaddress
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

VERSION = "3.0.8"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate JSON field")
    return result


def text(record, key):
    value = record.get(key)
    require(type(value) is str and value.strip() and value == value.strip(), key)
    return value


def digest(record, key):
    value = text(record, key)
    require(re.fullmatch("[0-9a-f]{64}", value) and value != "0" * 64, key)
    return value


def count(record, key, minimum=1):
    value = record.get(key)
    require(type(value) is int and value >= minimum, key)
    return value


def flags(record, *keys):
    for key in keys:
        require(record.get(key) is True, key)


def group(rows, key, names):
    require(
        type(rows) is list
        and len(rows) == len(names)
        and all(type(r) is dict for r in rows),
        key + " records",
    )
    result = {text(row, key): row for row in rows}
    require(set(result) == set(names), key + " coverage")
    return result


def same_data(rows):
    # Canonical digest of schema, partitions, primary keys, all fields and index metadata.
    samples = {(count(r, "rows"), digest(r, "dataset_sha256")) for r in rows}
    require(len(samples) == 1, "dataset mismatch")


def migration(runs, kind):
    cases = group(runs, "format", ("snapshot", "binlog"))
    target_ids = set()
    archives = set()
    for fmt, r in cases.items():
        require(
            text(r, "target") == kind and text(r, "backup_version") == "0.6.4",
            "target or Backup version",
        )
        flags(
            r,
            "source_offline",
            "s3_offline",
            "fresh_target",
            "backup_verified",
            "restored",
            "delete_verified",
            "upsert_verified",
            "autoid_verified",
            "search_verified",
            "cutoff_verified",
        )
        require(r.get("rebuild_index") is (fmt == "binlog"), "rebuild_index")
        archives.add(digest(r, "archive_sha256"))
        target_ids.add(text(r, "restore_id"))
        if kind == "operator_k8s":
            require(
                text(r, "operator_kind") == "Milvus"
                and text(r, "deployment") == "cluster",
                "Operator cluster",
            )
            text(r, "operator_version")
            text(r, "resource_uid")
            flags(r, "operator_ready")
            require(text(r, "server_version") == VERSION, "server_version")
        else:
            require(text(r, "provider") == "Zilliz Cloud", "provider")
            text(r, "cluster_id")
            text(r, "server_version")
            flags(r, "managed_cloud")
        states = group(r.get("checks"), "stage", ("source", "destination"))
        same_data(states.values())
    require(len(target_ids) == 2 and len(archives) == 2, "duplicate restore or archive")
    return "Snapshot and Binlog restored and checked on " + kind


def upgrade(runs, engine):
    phases = ("before", "upgraded", "rollback")
    stages = group(runs, "stage", phases)
    require([r["stage"] for r in runs] == list(phases), "upgrade order")
    same_data(runs)
    for r in runs:
        flags(r, "ready", "sdk_pass", "search_verified", "reopen_verified")
    for key in ("before", "rollback"):
        require(
            stages[key].get("version") == VERSION
            and digest(stages[key], "binary_sha256") == engine,
            key + " C2 build",
        )
    new = stages["upgraded"]
    version = text(new, "version")
    require(
        re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
        and tuple(map(int, version.split("."))) > (3, 0, 8),
        "newer version",
    )
    require(digest(new, "binary_sha256") != engine, "same binary")
    flags(new, "rebuilt_from_upstream", "upstream_clean")
    flags(stages["rollback"], "rollback_verified")
    files = count(new, "manual_files", 0)
    minutes = count(new, "manual_minutes", 0)
    return f"Round trip {VERSION} to {version}, {files} hand-edited files, {minutes} minutes"


def power(runs):
    group(runs, "stage", ("after_ack", "during_index", "during_compaction"))
    for r in runs:
        require(text(r, "fault") == "power_cut", "physical power interruption required")
        require(text(r, "boot_before") != text(r, "boot_after"), "boot ID unchanged")
        flags(r, "external_ack_log", "no_manual_flush", "reopened", "search_verified")
        require(
            count(r, "acked") == count(r, "matched_ack_rows"), "lost acknowledged rows"
        )
        require(
            digest(r, "ack_sha256") == digest(r, "matched_sha256"),
            "ack digest mismatch",
        )
    require(len({r["boot_after"] for r in runs}) == 3, "duplicate boot evidence")
    return "Three power-cut phases, acknowledged writes verified"


def install(runs, engine, release):
    group(runs, "stage", ("fresh", "repeat"))
    require([r["stage"] for r in runs] == ["fresh", "repeat"], "installation order")
    for r in runs:
        u = urlsplit(text(r, "url"))
        host = (u.hostname or "").lower().rstrip(".")
        require(
            u.scheme == "https"
            and u.username is None
            and u.password is None
            and u.port != 0
            and not u.fragment
            and "." in host
            and not host.endswith(
                (".localhost", ".local", ".test", ".internal", ".invalid", ".example")
            ),
            "public HTTPS URL",
        )
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            require(
                re.fullmatch(
                    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host
                ),
                "public hostname",
            )
        else:
            require(ip.is_global, "non-public IP")
        require(
            digest(r, "package_sha256") == release
            and digest(r, "binary_sha256") == engine,
            "installation artifact",
        )
        flags(
            r,
            "signature_verified",
            "no_prompt",
            "ready",
            "status_json",
            "search_verified",
        )
        require(
            count(r, "commands") == 1
            and count(r, "service_processes") == 1
            and count(r, "exit", 0) == 0,
            "installer invocation",
        )
        count(r, "pid")
        digest(r, "dataset_sha256")
    flags(runs[0], "empty_home", "downloaded")
    flags(runs[1], "clean_stop", "restart_verified")
    for key in ("pid", "url", "dataset_sha256"):
        require(runs[0][key] == runs[1][key], "repeat changed " + key)
    return "Fresh and repeated one-command install, restart and data checked"


CHECKS = {
    "upgrade_rollback": upgrade,
    "operator_k8s": lambda r: migration(r, "operator_k8s"),
    "saas": lambda r: migration(r, "saas"),
    "power_loss": power,
    "public_install": install,
}


def evaluate(root: Path, engine: str, release: str) -> dict[str, dict]:
    base = Path(root) / "external"
    results = {}
    for name, validate in CHECKS.items():
        evidence = base / (name + ".json")
        log = base / (name + ".log")
        try:
            require(
                not base.is_symlink()
                and not evidence.is_symlink()
                and not log.is_symlink(),
                "symlink not accepted",
            )
            if not evidence.exists():
                results[name] = dict(
                    status="BLOCKED", detail=f"Missing external/{name}.json"
                )
                continue
            require(evidence.is_file(), "expected regular JSON file")
            record = json.loads(
                evidence.read_text(encoding="utf-8"),
                object_pairs_hook=unique,
                parse_constant=lambda _: require(False, "invalid JSON number"),
            )
            require(type(record) is dict and count(record, "schema") == 1, "schema")
            require(digest(record, "engine_sha256") == engine, "wrong C2 build")
            params = {"upgrade_rollback": (engine,), "public_install": (engine, release)}
            detail = validate(record.get("runs"), *params.get(name, ()))
            expected = digest(record, "log_sha256")
            require(
                log.is_file() and log.stat().st_size > 0,
                "missing or empty evidence log",
            )
            sha = hashlib.sha256()
            content = False
            with log.open("rb") as f:
                for block in iter(lambda: f.read(65536), b""):
                    content = content or bool(block.strip())
                    sha.update(block)
            require(content and sha.hexdigest() == expected, "log digest mismatch")
            results[name] = dict(status="PASS", detail=detail)
        except (ValueError, OSError, RecursionError, OverflowError) as exc:
            reason = str(exc) if type(exc) is ValueError else type(exc).__name__
            results[name] = dict(status="FAIL", detail="Invalid evidence: " + reason)
    return results
