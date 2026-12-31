"""Synthetic evidence checks. Fixtures are temporary, never imported as real results."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import external


ENGINE = hashlib.sha256(b"test engine").hexdigest()
PACKAGE = hashlib.sha256(b"test package").hexdigest()
DATA = hashlib.sha256(b"example dataset").hexdigest()
LOG = b"synthetic fixture for validator unit tests only\n"
LOG_SHA = hashlib.sha256(LOG).hexdigest()


def records(name):
    if name in ("operator_k8s", "saas"):
        target = (
            dict(
                operator_kind="Milvus",
                deployment="cluster",
                operator_version="unit",
                resource_uid="unit",
                operator_ready=True,
            )
            if name == "operator_k8s"
            else dict(provider="Zilliz Cloud", cluster_id="unit", managed_cloud=True)
        )
        return [
            dict(
                format=fmt,
                target=name,
                backup_version="0.6.4",
                server_version="3.0.8",
                source_offline=True,
                s3_offline=True,
                fresh_target=True,
                backup_verified=True,
                restored=True,
                delete_verified=True,
                upsert_verified=True,
                autoid_verified=True,
                search_verified=True,
                cutoff_verified=True,
                rebuild_index=fmt == "binlog",
                archive_sha256=hashlib.sha256(fmt.encode()).hexdigest(),
                restore_id="id-" + fmt,
                checks=[
                    dict(stage=stage, rows=4590, dataset_sha256=DATA)
                    for stage in ("source", "destination")
                ],
                **target,
            )
            for fmt in ("snapshot", "binlog")
        ]
    if name == "upgrade_rollback":
        seq = [
            dict(
                stage=s,
                rows=4590,
                dataset_sha256=DATA,
                ready=True,
                sdk_pass=True,
                search_verified=True,
                reopen_verified=True,
                version="3.0.8",
                binary_sha256=ENGINE,
            )
            for s in ("before", "upgraded", "rollback")
        ]
        seq[1].update(
            version="3.0.9",
            binary_sha256=DATA,
            rebuilt_from_upstream=True,
            upstream_clean=True,
            manual_files=2,
            manual_minutes=4,
        )
        seq[2].update(rollback_verified=True)
        return seq
    if name == "power_loss":
        return [
            dict(
                stage=s,
                fault="power_cut",
                boot_before="one",
                boot_after="boot-" + s,
                external_ack_log=True,
                no_manual_flush=True,
                reopened=True,
                search_verified=True,
                acked=256,
                matched_ack_rows=256,
                ack_sha256=DATA,
                matched_sha256=DATA,
            )
            for s in ("after_ack", "during_index", "during_compaction")
        ]
    if name == "public_install":
        seq = [
            dict(
                stage=s,
                url="https://download.milvus.io/fixture",
                package_sha256=PACKAGE,
                binary_sha256=ENGINE,
                signature_verified=True,
                no_prompt=True,
                ready=True,
                status_json=True,
                search_verified=True,
                commands=1,
                service_processes=1,
                exit=0,
                pid=7,
                dataset_sha256=DATA,
            )
            for s in ("fresh", "repeat")
        ]
        seq[0].update(empty_home=True, downloaded=True)
        seq[1].update(clean_stop=True, restart_verified=True)
        return seq
    raise AssertionError(name)


def doc(name):
    return dict(
        schema=1, engine_sha256=ENGINE, log_sha256=LOG_SHA, runs=records(name)
    )


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.base = self.root / "external"
        self.base.mkdir()

    def submit(self, name, obj, expected="FAIL", log=LOG):
        path = self.base / (name + ".json")
        path.write_text(json.dumps(obj) if not isinstance(obj, str) else obj)
        event = self.base / (name + ".log")
        if log is not None:
            event.write_bytes(log)
        else:
            event.unlink(missing_ok=True)
        state = external.evaluate(self.root, ENGINE, PACKAGE)[name]
        self.assertEqual(state["status"], expected, state)
        self.assertTrue(state["detail"])

    def test_missing_is_blocked(self):
        statuses = external.evaluate(self.root, ENGINE, PACKAGE)
        self.assertEqual(len(statuses), 5)
        self.assertTrue(all(v["status"] == "BLOCKED" for v in statuses.values()))

    def test_valid_records(self):
        for name in external.CHECKS:
            self.submit(name, doc(name), "PASS")

    def test_malformed_or_missing_fields(self):
        for name in external.CHECKS:
            for obj in (
                None,
                False,
                "{",
                '{"schema":1,"schema":1}',
                "NaN",
                [],
                {"status": "PASS"},
            ):
                self.submit(name, obj)
            for val in (None, {}, [], [True], records(name)[:-1], records(name) * 2):
                self.submit(name, dict(doc(name), runs=val))
            for field, val in (
                ("engine_sha256", DATA),
                ("log_sha256", DATA),
                ("schema", True),
            ):
                self.submit(name, dict(doc(name), **{field: val}))
            for log in (None, b"", b"edited"):
                self.submit(name, doc(name), log=log)
            for i, row in enumerate(records(name)):
                for field in row:
                    with self.subTest(name=name, i=i, field=field):
                        obj = doc(name)
                        del obj["runs"][i][field]
                        self.submit(name, obj)

    def test_invalid_claims(self):
        for name, index, field, value in [
            ("upgrade_rollback", 1, "version", "3.0.8"),
            ("upgrade_rollback", 1, "manual_files", False),
            ("upgrade_rollback", 1, "manual_minutes", -1),
            ("upgrade_rollback", 2, "dataset_sha256", LOG_SHA),
            ("upgrade_rollback", 2, "binary_sha256", LOG_SHA),
            ("operator_k8s", 1, "format", "snapshot"),
            ("operator_k8s", 0, "deployment", "standalone"),
            ("operator_k8s", 1, "rebuild_index", 1),
            ("operator_k8s", 0, "source_offline", "true"),
            ("saas", 0, "managed_cloud", False),
            ("saas", 0, "provider", "local"),
            ("saas", 0, "restore_id", "id-binlog"),
            ("power_loss", 0, "fault", "SIGKILL"),
            ("power_loss", 0, "boot_after", "one"),
            ("power_loss", 1, "matched_ack_rows", 255),
            ("power_loss", 2, "matched_sha256", LOG_SHA),
            ("public_install", 0, "url", "https://127.0.0.1/x"),
            ("public_install", 0, "commands", 2),
            ("public_install", 0, "signature_verified", 1),
            ("public_install", 1, "exit", 1),
            ("public_install", 1, "pid", 8),
        ]:
            with self.subTest(name=name, index=index, field=field):
                obj = doc(name)
                obj["runs"][index][field] = value
                self.submit(name, obj)
        for field, value in (
            ("rows", 0),
            ("rows", False),
            ("rows", 4589),
            ("dataset_sha256", LOG_SHA),
        ):
            obj = doc("saas")
            obj["runs"][0]["checks"][1][field] = value
            self.submit("saas", obj)


if __name__ == "__main__":
    unittest.main()
