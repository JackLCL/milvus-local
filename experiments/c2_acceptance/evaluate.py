"""Offline gate for the C2 feasibility experiment. Read only the normalized test evidence."""
import csv
import json
import re
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import external
import reliability
from rpcmore.sources import FIXED
from compare import differences

HERE = Path(__file__).resolve().parent
SIDES = ('local', 'compose')
STAGES = 'package surface rest sdk features admin replica export auth recovery storage_v3 guards rpcmore rpcexternal stream lingua'.split()


def unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError('duplicate JSON key')
    return data


def read(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def table(path, header, rows):
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)


class Report:
    def __init__(self, root):
        self.root = root
        self.contract = read(HERE / 'contract.json')
        self.identity = read(root / 'identity.json')
        self.profile = self.identity['profile']
        require(self.profile in ('core', 'full'), 'unknown profile')
        self.pin = dict(self.contract['pin'])
        require(self.identity['core'] == self.pin['core'], 'wrong server source')
        for name in ('release', 'engine'):
            value = self.identity[name]
            require(re.fullmatch(r'[a-f0-9]{64}', value) and value != '0' * 64, 'bad digest ' + name)
            self.pin[name] = value
        self.gates = {}
        self.calls = {side: defaultdict(set) for side in SIDES}
        self.positive = {side: defaultdict(set) for side in SIDES}
        self.surface = {}
        self.errors = []
        self.rows = []

    def load(self, name):
        return read(self.root / (name + '.json'))

    def check(self, name, passed, details, blocked=False):
        require(name not in self.gates, 'duplicate gate')
        self.gates[name] = dict(status='PASS' if passed else 'BLOCKED' if blocked else 'FAIL',
                                detail=details)

    def package(self):
        p = self.load('package/package')
        for k in ('core', 'engine', 'release', 'stock'):
            require(p[k] == self.pin[k], 'mismatched artifact ' + k)
        require(p['package_bytes'] == self.identity['bytes'] and
                p['installed_bytes'] == self.identity['extracted'] > 0 and p['extract_s'] > 0,
                'package size or extraction evidence')
        installs = self.load('installation/summary')
        require(installs['sha256'] == p['release'] and installs['engine'] == p['engine']
                and installs['bytes'] == p['package_bytes'], 'installation evidence')
        self.check('safe_installation', installs['status'] == 'PASS'
                   and installs['passed'] == len(installs['tests']) == len(self.contract['installation'])
                   and set(installs['tests']) == set(self.contract['installation']), installs['passed'])
        expected = dict(self.contract['source_files'])
        http = 'internal/distributed/proxy/httpserver/handler_v2.go'
        if p['source_files'][http] == self.contract['patched_http_v2']:
            expected[http] = self.contract['patched_http_v2']
        self.check('source_inputs', p['source_files'] == expected == self.identity['sources']
                   and p['public_rpc_count'] == 149,
                   dict(native=p['core'], checked_files=len(expected), rpc=p['public_rpc_count']))
        budget = os.getenv('MILVUS_LOCAL_MAX_DOWNLOAD_BYTES')
        if budget is not None:
            require(budget.isdecimal() and int(budget) > 0, 'bad download budget')
            self.check('download_budget', 0 < p['package_bytes'] < int(budget),
                       dict(bytes=p['package_bytes'], limit_exclusive=int(budget)))
        fields = ('single_file', 'reject_truncation', 'no_overwrite', 'repeat_start', 'json_status',
                  'error_json', 'bad_command_nonzero', 'stop')
        self.check('cli_single_process', all(p[k] is True for k in fields)
                   and p['service_processes'] == 1 and p['stop_twice_exit'] == 0,
                   dict(processes=p['service_processes'], extract_s=p['extract_s'], start_s=p['start_s']))
        self.check('idempotent_install', p['same_version_exit'] == p['live_install_exit'] == 0 and p['no_overwrite'],
                   dict(exit=p['same_version_exit'], unchanged=p['no_overwrite']))

    def paired(self, kind):
        a, b = [self.load(kind + '/' + side) for side in SIDES]
        names = set(self.contract[kind])
        require(names == set(a) == set(b), 'missing or additional case in ' + kind)
        bad = set(differences(a, b, names))
        if kind == 'surface':
            self.surface = {side: data for side, data in zip(SIDES, (a, b))}
            require(sum(key.startswith('RPC ') for key in a) == 149 and len(a) == 272, 'protocol drift')
            for key, data in a.items():
                if not ('grpc' in data if key.startswith('RPC ') else data.get('http') == 200):
                    bad.add(key)
        else:
            routes = {k.split(' /')[1].replace('v2/vectordb/', '') for k in self.contract['surface']
                      if not k.startswith('RPC ')}
            require(len(routes) == 123 and routes <= names and len(names) == 134, 'route coverage')
            for key, row in a.items():
                oracle = self.contract['rest_oracles'][key]
                if (row.get('met') is not True or row.get('http') != 200
                        or any(k not in row or row[k] != v for k, v in oracle.items())
                        or 'expected' in oracle and row.get('actual') != oracle['expected']):
                    bad.add(key)
                self.rows.append([kind, key, 'FAIL' if key in bad else row['expect'], a[key], b[key]])
        self.check(kind, not bad, dict(total=len(a), failures=sorted(bad)))

    def sdk(self):
        data = self.load('sdk/result')
        require(data['server_version'] == self.pin['version'] and data['local'] == self.pin['engine']
                and data['compose'] == self.pin['image'], 'SDK identity')
        require(set(data['clients']) == set(self.contract['sdk_versions']), 'missing SDK')
        raw = {side: self.load('sdk/' + side) for side in SIDES}
        for side, report in raw.items():
            require(report['artifact'] == data[side] and report['server'] == self.pin['version']
                    and report['leftover'] == [], 'SDK environment ' + side)
        for name, client in data['clients'].items():
            require(client['sdk_version'] == self.contract['sdk_versions'][name], name + ' version')
            keys = set(self.contract['sdk'])
            require(set(client['cases']) == keys and len(keys) == 22, name + ' manifest')
            failed = []
            for key, row in client['cases'].items():
                ok = row['result'] == 'pass'
                for side in SIDES:
                    actual = raw[side]['clients'][name]
                    ok &= (actual['exit'] == client[side + '_exit'] == 0 and set(actual['checks']) == keys
                           and actual['checks'][key] == row[side] == row['expected']
                           and type(row[side]) is type(row['expected']))
                if not ok:
                    failed.append(key)
                self.rows.append([name, key, 'pass' if ok else 'FAIL', row['local'], row['compose']])
            self.check('sdk_' + name, not failed, dict(total=len(keys), failures=failed))

    def features(self):
        data = self.load('features/results')
        catalog = read(HERE / 'features/cases.json')
        expected = {(group, name) for group, names in catalog.items() for name in names}
        require(data['version'] == self.pin['version'] and len(data['cases']) == len(expected) == 74
                and {(c['group'], c['name']) for c in data['cases']} == expected, 'feature manifest')
        failed = []
        for group in catalog:
            meta = data['metadata'][group]
            require(meta['local']['artifact'] == self.pin['engine']
                    and meta['compose']['artifact'] == self.pin['image']
                    and all(meta[s]['driver'] == '3.0.7' for s in SIDES), 'feature build')
        for row in data['cases']:
            name = row['name']
            a, b = row['local'], row['compose']
            ok = (row['status'] == 'same' and a['status'] == b['status'] == 'pass'
                  and a['case'] == b['case'] == name and a['result'] == b['result'])
            if not ok:
                failed.append(name)
            for side in SIDES:
                for rpc in row[side]['rpc']:
                    self.calls[side][rpc].add(name)
                    if ok:
                        self.positive[side][rpc].add(name)
            self.rows.append(['features', name, 'pass' if ok else 'FAIL', a.get('code', a.get('result')),
                              b.get('code', b.get('result'))])
        self.check('features', not failed, dict(total=len(expected), failures=failed))

    def admin(self):
        x = self.load('admin/summary')
        require(x['coverage_ok'] and x['version'] == self.pin['version'] and x['sdk'] == '3.0.7'
                and x['engine'] == self.pin['engine'] and x['image'] == self.pin['image'], 'admin identity')
        require(len(x['cases']) == len(self.contract['admin']) == x['total']
                and {r['case']: r['intent'] for r in x['cases']} == self.contract['admin'], 'admin manifest')
        states = {'equal_success': 'ok', 'equal_rejection': 'error',
                  'equal_probe_error': 'error', 'equal_unimplemented': 'transport'}
        bad = []
        for row in x['cases']:
            name, verdict = row['case'], row['verdict']
            ok = (row['local'] == row['compose'] and verdict in states
                  and states[verdict] == row['local']['status'] and
                  (row['intent'] == 'probe' or verdict == {'positive': 'equal_success',
                                                          'negative': 'equal_rejection'}[row['intent']]))
            for side in SIDES:
                if not row[side + '_rpc'] or not row[side + '_wire']:
                    ok = False
                for rpc in row[side + '_rpc']:
                    self.calls[side][rpc].add(name)
                    if ok and verdict == 'equal_success' and rpc + '=0' in row[side + '_wire']:
                        self.positive[side][rpc].add(name)
            if not ok:
                bad.append(name)
            self.rows.append(['admin', name, verdict if ok else 'FAIL', row['local'], row['compose']])
        counts = Counter(r['verdict'] for r in x['cases'])
        self.check('admin_comparison', not bad, dict(counts=counts, failures=bad))
        self.check('admin_probes', not counts['equal_probe_error'], dict(common_errors=counts['equal_probe_error']), True)

    def replica(self):
        data = self.load('replica/review')
        actual = {s: self.load('replica/' + s) for s in SIDES}
        require(data['version'] == self.pin['version'] and data['wal'] == {
            'local': 'Woodpecker', 'compose': 'RocksMQ'}, 'wrong replication environment')
        positive = {'UpdateReplicateConfiguration', 'GetReplicateInfo', 'DumpMessages'}
        require(set(data['cases']) == positive | {'ReplicateMessage', 'CreateReplicateStream'},
                'replication manifest')
        bad = []
        for rpc, row in data['cases'].items():
            a, b = row['local'], row['compose']
            ok = a == b == actual['local'][rpc] == actual['compose'][rpc] and a['met'] is True
            if not ok:
                bad.append(rpc)
            for side in SIDES:
                self.calls[side][rpc].add('replica.' + rpc)
                if ok and rpc in positive:
                    self.positive[side][rpc].add('replica.' + rpc)
            self.rows.append(['replica', rpc, 'FAIL' if not ok else 'positive' if rpc in positive
                              else 'negative', a, b])
        self.check('replica_single_primary', not bad, dict(total=5, failures=bad))

    def storage_v3(self):
        a, b = [self.load('storage_v3/' + s) for s in SIDES]
        keys = ('create', 'add', 'drop', 'write', 'read')
        self.check('storage_v3', a == b and all(a.get(k) is True for k in keys),
                   dict(local=a, compose=b))
        for key in keys:
            self.rows.append(['storage_v3', key, 'pass' if a.get(key) is b.get(key) is True else 'FAIL',
                              a.get(key), b.get(key)])

    def export(self):
        summary = self.load('export/summary')
        a, b = [self.load('export/' + s) for s in SIDES]
        keys = {'ExportSnapshot', 'GetExportSnapshotState', 'RestoreExternalSnapshot'}
        require(set(a) == set(b) == set(summary['cases']) == keys
                and summary['version'] == self.pin['version'], 'export manifest')
        state = a['GetExportSnapshotState']
        restored = a['RestoreExternalSnapshot']
        ok = (a == b and state['metadata_present'] and state['files'] == state['copied'] > 0
              and state['progress'] == 100 and restored['rows_equal'] and restored['source'] == 13
              and restored['restored'] == 12 and all(a[k]['code'] == 0 and a[k]['met'] for k in keys))
        for rpc in sorted(keys):
            self.rows.append(['export', rpc, 'pass' if ok else 'FAIL', a[rpc], b[rpc]])
            for side in SIDES:
                self.calls[side][rpc].add('export.' + rpc)
                if ok:
                    self.positive[side][rpc].add('export.' + rpc)
        self.check('external_snapshot', ok, restored)

    def additional(self, group):
        data = self.load(group + '/summary')
        raw = {s: self.load(group + '/' + s) for s in SIDES}
        names = set(self.contract[group])
        require(data['version'] == self.pin['version'] and set(data['cases']) == names
                and all(set(rows) == names for rows in raw.values()), group + ' manifest')
        bad, positive = [], []
        fixed = set(self.contract['fixed_rejections'])
        if group in ('rpcmore', 'stream'):
            require(data['engine'] == self.pin['engine'] and data['image'] == self.pin['image'], 'RPC identity')
        if group == 'rpcmore':
            require(data['source'] == self.pin['core'], 'RPC version')
        for rpc, row in data['cases'].items():
            a, b = row['local'], row['compose']
            ok = a == b == raw['local'][rpc] == raw['compose'][rpc] and a['met'] is True
            intended = group != 'rpcmore' or rpc not in fixed | {'LoadBalance', 'CreateReplicateStream'}
            if intended:
                ok = ok and a['code'] == 0 and (group == 'rpcexternal' or a['positive'] is True)
            elif rpc in fixed:
                flag = 'unsupported' if rpc == 'ReplicateMessage' else 'reason_matches'
                ok = ok and a['classification'] == 'fixed_rejection' and a[flag] is True and (
                    a['code'] == FIXED[rpc][0] and len(row['sources']) > 0 and not a['positive'])
            elif rpc == 'LoadBalance':
                ok = ok and a['code'] != 0 and a['rows'] == [1] and a['empty_code'] == 0
            elif rpc == 'CreateReplicateStream':
                ok = ok and a['classification'] == 'requires_secondary' and a['fence'] and (
                    a['row_count_before_fence'] == 1 and a['replayed_in_wal'] == a['confirmations'] == 0)
            if rpc == 'AlterCollectionFunction':
                ok = ok and (a['before'], a['after']) == (8, 4) and a['rows'] == [
                    [1, [1, 2, 3, 1]], [2, [1, 2, 3, 4]]]
            if rpc == 'TransferReplica':
                ok = ok and a['assigned'] and a['rows'] == [1]
            if rpc == 'TransferNode':
                ok = ok and a['moved']
            if rpc == 'ListRefreshExternalCollectionJobs':
                ok = ok and a['matches'] == 1 and a['secret_redacted']
            if rpc == 'BatchUpdateManifest':
                ok = ok and (a['before'], a['after'], a['rechecked']) == (1, 2, 2) and a['rows_match']
            if rpc == 'GetRefreshExternalCollectionProgress':
                ok = ok and a['rows'] == 24 and a['progress'] == 100 and a['rows_match']
            if group == 'stream':
                ok = ok and a['confirmed'] == a['sent'] == 5 and a['checkpoint_reached'] and a['all_clocks_match']
                ok = ok and a['row'] == [19, [0, 1, 2, 3]] and a['events'] == [2, 5, 5, 14, 34]
                for side in SIDES:
                    trace = self.load('stream/' + side + '-ticks')
                    ok = ok and sum(len(e['sent_ticks']) for e in trace) == 5 and all(
                        e['sent_ticks'] == e['confirmed_ticks'] and e['checkpoint_at_or_after_last'] for e in trace)
            if not ok:
                bad.append(rpc)
            elif intended:
                positive.append(rpc)
            for side in SIDES:
                self.calls[side][rpc].add(group + '.' + rpc)
                if ok and intended:
                    self.positive[side][rpc].add(group + '.' + rpc)
            self.rows.append([group, rpc, 'FAIL' if not ok else 'positive' if intended else
                              a['classification'], a, b])
        self.check(group, not bad, dict(total=len(names), positive=sorted(positive), failures=bad))

    def language(self):
        x = self.load('lingua/summary')
        require(x['engine'] == self.pin['engine'], 'lingua identity')
        checks = x['checks']
        ok = checks == self.contract['lingua'] and len(set(checks)) == 7
        for g in ('core', 'advanced'):
            events = reliability.read_events(self.root / 'features' / (g+'.local.jsonl'))
            cold, = [e for e in events if 'cold_model' in e]
            ok = ok and cold['cold_model'] and not cold['configured'] and not cold['cache_on_start'] and cold['size']==93229056
        self.check('lingua_cold_start_and_cache', ok, dict(cold_starts=2, checks=checks))

    def coverage(self):
        rows, no_positive = [], []
        names = {k[4:] for k in self.contract['surface'] if k.startswith('RPC ')}
        matched = names.intersection(*[set(self.calls[s]) for s in SIDES])
        for name in sorted(names):
            key = 'RPC ' + name
            left, right = (self.surface[s][key] for s in SIDES)
            common = self.positive['local'][name] & self.positive['compose'][name]
            cases = self.calls['local'][name] & self.calls['compose'][name]
            if not common and not (left.get('grpc') == right.get('grpc') == 'UNIMPLEMENTED'):
                no_positive.append(name)
            rows.append([name, json.dumps(left), json.dumps(right), len(cases), len(common), ', '.join(sorted(cases))])
        table(self.root / 'rpc.csv', ['RPC', 'Local probe', 'Compose probe', 'Shared scenarios',
                                     'Successful scenarios on both', 'Scenario names'], rows)
        self.check('rpc_exercised', names == matched, dict(covered=len(matched), missing=sorted(names-matched)))
        fixed = sorted(set(no_positive) & set(self.contract['fixed_rejections']))
        self.check('rpc_positive_evidence', not no_positive, dict(unconfirmed=no_positive,
                   fixed_rejections=fixed, other=sorted(set(no_positive)-set(fixed))), blocked=True)

    def guards(self):
        expected = {k: self.identity[k] for k in ('core', 'bytes', 'extracted', 'engine', 'release')}
        require(self.load('guards/artifacts') == expected, 'wrong guard artifacts')
        reliability.evaluate(self.root / 'guards', self.pin, self.check, self.profile)

    def run(self):
        suites = {'package': self.package, 'surface': lambda: self.paired('surface'),
                  'rest': lambda: self.paired('rest'), 'sdk': self.sdk, 'features': self.features,
                  'admin': self.admin, 'replica': self.replica, 'auth': self.auth, 'lingua': self.language,
                  'rpcmore': lambda: self.additional('rpcmore'), 'stream': lambda: self.additional('stream'),
                  'rpcexternal': lambda: self.additional('rpcexternal'),
                  'export': self.export, 'storage_v3': self.storage_v3,
                  'recovery': self.recovery,
                  'guards': self.guards, 'coverage': self.coverage}
        for name, suite in suites.items():
            try:
                suite()
            except (OSError, KeyError, AttributeError, TypeError, ValueError, IndexError) as exc:
                self.errors.append(name + ': ' + repr(exc))
                self.check('invalid_' + name, False, self.errors[-1])
        external_gates = external.evaluate(self.root, self.pin['engine'], self.pin['release'])
        (self.root / 'external-status.json').write_text(json.dumps(external_gates, indent=2)+'\n')
        stages = self.root / 'stages.txt'
        if stages.exists():
            log = [r.split() for r in stages.read_text().splitlines()]
            if sorted(r[0] for r in log if len(r) == 2) != sorted(STAGES) or len(log) != len(STAGES):
                self.errors.append('incomplete stage log')
            expected_failures = {'features': 'features', 'auth': 'cli_with_authorization',
                                 'admin': 'admin_comparison', 'replica': 'replica_single_primary',
                                 'export': 'external_snapshot', 'storage_v3': 'storage_v3',
                                 'rest': 'rest', 'surface': 'surface', 'recovery': 'crash_during_recovery'}
            for row in log:
                if len(row) == 2 and row[1] != '0':
                    gate = self.gates.get(expected_failures.get(row[0]))
                    if not gate or gate['status'] == 'PASS':
                        self.errors.append('unexplained nonzero stage exit: ' + row[0])
        counts = Counter(v['status'] for v in self.gates.values())
        rc = 2 if self.errors else int(bool(counts['FAIL'] or counts['BLOCKED']))
        omitted = [] if self.profile == 'full' else [
            '1cpu_512MiB_1GiB', 'disk_pressure_ack', 'disk_full_recovery']
        result = dict(exit=rc, profile=self.profile, version=self.pin['version'], pins=self.pin,
                      gates=self.gates, counts=counts, errors=self.errors, not_run=omitted,
                      external_counts=Counter(v['status'] for v in external_gates.values()))
        (self.root / 'acceptance.json').write_text(json.dumps(result, indent=2, ensure_ascii=False)+'\n')
        table(self.root / 'cases.csv', ['Group', 'Check', 'Result', 'Local', 'Compose'],
              ([g, k, v, json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False)]
               for g, k, v, a, b in self.rows))
        return result

    def auth(self):
        report = self.load('auth/summary')
        require(report['engine'] == self.pin['engine'] and report['image'] == self.pin['image']
                and report['version'] == self.pin['version'], 'auth identity')
        require(len(report['cases']) == 27 and {r['case'] for r in report['cases']} == set(self.contract['auth']),
                'auth manifest')
        failures = []
        for row in report['cases']:
            ok = (row['local'] == row['compose'] and row['local']['value'] == row['expected']
                  == self.contract['auth'][row['case']] and row['verdict'] in ('equal_success','equal_rejection'))
            if not ok:
                failures.append(row['case'])
            self.rows.append(['auth', row['case'], row['verdict'] if ok else 'FAIL', row['local'], row['compose']])
        self.check('authorization', not failures and report['auth_ok'], dict(counts=report['counts'], failures=failures))
        cli = report['cli']
        self.check('cli_with_authorization', report['cli_ok'] and cli['start']['exit'] == 0
                   and cli['status']['ready'] and cli['stop_exit'] == 0, cli)
        self.check('auth_env_override', report['env_override_effective'] and
                   cli['env_override']['anonymous_status'] == 401 and cli['env_override']['anonymous_code'] == 1800
                   and cli['env_override']['start_exit'] == 0 and cli['env_override']['same_pid']
                   and cli['env_override']['authenticated'] == cli['env_override']['restart_root'] == [200, 0]
                   and cli['env_override']['restart_anonymous'] == [401, 1800], cli['env_override'])

    def recovery(self):
        data = self.load('recovery/summary')
        require(data['sha256'] == self.pin['engine'], 'recovery identity')
        self.check('crash_during_recovery', data['status'] == 'PASS' and not data['explicit_flush']
                   and data['ack'] == data['verified'] == data['count'] == data['rows'] == 1024
                   and data['dimension'] == 32 and not data['ready_at_interrupt'] and data['engine_exit']
                   and data['marker_offset'] >= data['log_start'] and 'recovering' in data['marker']
                   and len({data[k + '_pid'] for k in ('first','second','final')}) == 3,
                   data, blocked=data['inconclusive'])


if __name__ == '__main__':
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        sys.exit(2)
    try:
        result = Report(Path(sys.argv[1])).run()
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print('Invalid acceptance identity:', exc, file=sys.stderr)
        sys.exit(2)
    for key, verdict in result['gates'].items():
        print(verdict['status'], key, str(verdict['detail'])[:240])
    print('Not run in this profile', result['not_run'])
    print('External checks (separate)', result['external_counts'])
    print('Local exit', result['exit'], dict(result['counts']))
    sys.exit(result['exit'])
