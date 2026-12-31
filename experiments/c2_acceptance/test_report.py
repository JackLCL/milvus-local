"""Regression tests on private copies of the normalized evidence. No server needed."""
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from evaluate import Report


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        base = Path(os.environ['C2_EVIDENCE'])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copyfile(base / 'identity.json', self.root / 'identity.json')
        self.full = json.loads((self.root / 'identity.json').read_text())['profile'] == 'full'
        for source in base.glob('*/*.json*'):
            target = self.root / source.relative_to(base)
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(source, target)

    def alter(self, name, mutate):
        path = self.root / name
        lines = path.suffix == '.jsonl'
        data = [json.loads(l) for l in path.read_text().splitlines()] if lines else json.loads(path.read_text())
        mutate(data)
        path.write_text(''.join(json.dumps(r)+'\n' for r in data) if lines else json.dumps(data))

    def verdict(self, name):
        return Report(self.root).run()['gates'][name]['status']

    def test_missing_method_both_sides(self):
        for side in ('local', 'compose'):
            self.alter('surface/%s.json' % side, lambda d: d.pop('RPC Insert'))
        self.assertEqual(Report(self.root).run()['exit'], 2)

    def test_same_rest_error_not_a_pass(self):
        for side in ('local', 'compose'):
            self.alter('rest/%s.json' % side, lambda d: d['aliases/create'].update(code=1100))
        self.assertEqual(self.verdict('rest'), 'FAIL')

    def test_false_sdk_summary(self):
        self.alter('sdk/local.json', lambda d: d['clients']['go']['checks'].update(get=[]))
        self.assertEqual(self.verdict('sdk_go'), 'FAIL')

    def test_image_drift(self):
        self.alter('admin/summary.json', lambda d: d.update(image='other'))
        self.assertEqual(Report(self.root).run()['exit'], 2)

    def test_admin_same_unexpected_error(self):
        def break_result(d):
            row = d['cases'][0]
            row['local'] = row['compose'] = dict(status='error', code=123)
        self.alter('admin/summary.json', break_result)
        self.assertEqual(self.verdict('admin_comparison'), 'FAIL')

    def test_auth_leak(self):
        self.alter('auth/summary.json', lambda d: d['cases'][0]['local'].update(value='allowed'))
        self.assertEqual(self.verdict('authorization'), 'FAIL')

    def test_auth_cannot_disappear_after_restart(self):
        self.alter('auth/summary.json', lambda d: d['cli']['env_override'].update(restart_anonymous=[200, 0]))
        self.assertEqual(self.verdict('auth_env_override'), 'FAIL')

    def test_cold_download_requires_clean_start(self):
        self.alter('features/core.local.jsonl', lambda rows: next(e for e in rows if 'cold_model' in e)
                   .update(cache_on_start=True))
        self.assertEqual(self.verdict('lingua_cold_start_and_cache'), 'FAIL')

    def test_unrecognized_lingua_check(self):
        self.alter('lingua/summary.json', lambda d: d['checks'].__setitem__(2, 'unchecked'))
        self.assertEqual(self.verdict('lingua_cold_start_and_cache'), 'FAIL')

    def test_stream_ack_mismatch(self):
        self.alter('stream/local-ticks.json', lambda rows: rows[0].update(confirmed_ticks=[-1]))
        self.assertEqual(self.verdict('stream'), 'FAIL')

    def test_unsafe_installer(self):
        self.alter('installation/summary.json', lambda d: d['tests'].pop())
        self.assertEqual(self.verdict('safe_installation'), 'FAIL')

    @patch.dict(os.environ, MILVUS_LOCAL_MAX_DOWNLOAD_BYTES="1000000")
    def test_byte_limit_not_rounded_mib(self):
        for n, expected in ((1000000, 'FAIL'), (999999, 'PASS')):
            self.alter('identity.json', lambda d: d.update(bytes=n))
            self.alter('guards/artifacts.json', lambda d: d.update(bytes=n))
            self.alter('package/package.json', lambda d: d.update(package_bytes=n))
            self.alter('installation/summary.json', lambda d: d.update(bytes=n))
            self.assertEqual(self.verdict('download_budget'), expected)

    def test_missing_recovery_marker(self):
        self.alter('recovery/summary.json', lambda d: d.update(marker_offset=0))
        self.assertEqual(self.verdict('crash_during_recovery'), 'FAIL')

    def test_corrupt_restore(self):
        def break_result(rows):
            next(r for r in rows if r.get('name') == 'binlog').update(hnsw_rows=1)
        self.alter('guards/migration.jsonl', break_result)
        self.assertEqual(self.verdict('backup_compose_binlog'), 'FAIL')
        self.assertEqual(self.verdict('backup_compose_snapshot'), 'PASS')

    def test_pressure_drops_ack(self):
        if not self.full: self.skipTest('full profile only')
        self.alter('guards/ack.jsonl', lambda rows: next(r for r in rows if r['phase'] == 'postcheck')
                   .update(confirmed_exact=13999))
        self.assertEqual(self.verdict('disk_pressure_ack'), 'FAIL')

    def test_short_limit_run(self):
        if not self.full: self.skipTest('full profile only')
        self.alter('guards/cert.jsonl', lambda rows: next(r for r in rows
                   if r['phase'] == 'checked' and r['op'] == 'soak').update(seconds=1))
        self.assertEqual(self.verdict('1cpu_512MiB_1GiB'), 'FAIL')

    def test_mismatched_package(self):
        self.alter('identity.json', lambda d: d.update(release='1' * 64))
        self.assertEqual(Report(self.root).run()['exit'], 2)

    def test_blocked_evidence_cannot_turn_green(self):
        r = Report(self.root).run()
        self.assertEqual(r['exit'], 1)
        self.assertEqual(r['gates']['rpc_positive_evidence']['status'], 'BLOCKED')
        checks = json.loads((self.root / 'external-status.json').read_text())
        self.assertEqual(checks['power_loss']['status'], 'BLOCKED')
        self.assertEqual(r['errors'], [])


if __name__ == '__main__':
    unittest.main()
