"""Validate recovery and migration events produced by the isolated local fixtures."""
import json
from pathlib import Path


def read_events(path):
    return [json.loads(row) for row in path.read_text().splitlines()]


def phases(events, name):
    return [e for e in events if e.get('phase') == name]


def one(events, phase, **attrs):
    event, = [e for e in phases(events, phase) if all(e[k] == v for k, v in attrs.items())]
    return event


def evaluate(root: Path, pin, check, profile):
    events = read_events(root / 'restart.jsonl')
    writes = [e['crash_after_ack'] for e in events if e.get('flush') is False and 'crash_after_ack' in e]
    reads = [e['ack_recovered'] for e in events if 'ack_recovered' in e]
    starts = [e for e in events if 'start' in e]
    check('crash_after_ack', writes == reads == [256, 256] and events[-1]['complete']
          and [e['ack_recovered_total'] for e in events if 'ack_recovered_total' in e] == [512]
          and len(starts) == 3 and all(e['ready'] and e['server_processes'] == 1
                                      and e['repeated_start'] for e in starts), dict(written=writes, recovered=reads))

    ev = read_events(root / 'migration.jsonl')
    src = one(ev, 'source_check')
    off = one(ev, 'source_stopped')
    images = one(ev, 'target_check')['images']
    base = one(ev, 'verified', name='source')
    shared = (src['sha256'] == pin['engine'] and src['backup_version'] == '0.6.4'
              and src['backup_sha256'] == pin['backup']
              and images['milvusdb/milvus:v3.0.8'] == pin['image'] and off['local_offline'] and off['s3_offline']
              and off['inserted_after_backup'] == 1 and base['version'] == pin['version']
              and base['collections'] == 3 and base['hnsw_rows'] == 4590 and base['deletes'] == 18
              and base['upserts'] == 36 and all(base[k] is True for k in (
                  'after_backup_row_absent','auto_id_exact','field_types_and_values','flat_cosine',
                  'hnsw_f32_exact','strong')))
    for mode in ('snapshot', 'binlog'):
        backup = one(ev, 'backup', format=mode)
        target = one(ev, 'target_ready', mode=mode)
        restored = one(ev, 'restored', format=mode)
        verify = one(ev, 'verified', name=mode)
        post = one(ev, 'postcheck', mode=mode)
        removed = one(ev, 'project_removed', mode=mode)
        order = [ev.index(e) for e in (base, backup, off, target, restored, verify, post, removed)]
        check('backup_compose_' + mode, shared and order == sorted(order)
              and backup['verified_hashes'] and not backup['archived_source_credentials']
              and backup['objects'] > 0 and target['containers'] == 3 and target['empty']
              and target['fresh'] and target['mq'] == 'rocksmq' and target['host_binds'] == 0
              and restored['rebuild_index'] is (mode == 'binlog') and verify == dict(base, name=mode)
              and post['hashes_still_valid'] and post['auto_id_new_unique']
              and removed['containers'] == removed['volumes'] == removed['networks'] == 0,
              dict(collections=verify['collections'], rows_hnsw=verify['hnsw_rows'], **restored))

    if profile == "core":
        return
    for test, n in [('cert', 40000), ('fault', 20000), ('ack', 14000)]:
        ev = read_events(root / (test + '.jsonl'))
        samples = read_events(root / (test + '-resource.jsonl'))
        init = one(ev, 'init')
        free = min(e['free'] for e in samples)
        ok = (ev[-1]['phase'] == 'complete' and init['device_bytes'] == 2**30 and init['mem'] == 512
              and init['cpus'].isdigit() and init['cpus'] != init['client'] and init['dim'] == 384
              and init['engine'] == pin['engine'] and init['package'] == pin['release']
              and len(samples) > 1 and all(e['swap'] == e['oom'] == 0 and e['peak'] <= 512*2**20
                                          for e in samples + ev))
        detail = dict(min_free_MiB=round(free/2**20, 3), rows=n)
        if test == 'ack':
            before = one(ev, 'confirmed_before')
            after = one(ev, 'postcheck')
            ack = one(ev, 'outcome')['ack']
            # A timed-out request may or may not commit. Never count it as acknowledged.
            extra = after['additional_rows']
            check('disk_pressure_ack', ok and before['unflushed'] == 4000
                  and before['count'] == after['confirmed_exact'] == n
                  and one(ev, 'interrupted')['ack'] == ack and after['total'] == n + extra
                  and extra in (0, 200) and (not ack or extra == 200),
                  dict(detail, extra_ack=ack, extra=extra, confirmed=after['confirmed_exact']))
            continue
        full = [e for e in phases(ev, 'data_check') if e['checked'] == n]
        queries = phases(ev, 'checked')
        ok = (ok and len(full) == 2 and len({e['digest'] for e in full}) == 1
              and len(full[0]['digest']) == 64 and len(queries) == 3
              and len(phases(ev, 'indexed')) == len(phases(ev, 'quality')) == 3
              and all(e['indexed'] == n and e['pending'] == 0 for e in phases(ev, 'indexed'))
              and all(e['queries'] == e['self_hits'] > 0 for e in queries)
              and all(e['recall_at_10'] == 1 for e in phases(ev, 'quality')))
        if test == 'cert':
            soak = one(ev, 'checked', op='soak')
            check('1cpu_512MiB_1GiB', ok and init['mode'] == 'flat' and soak['seconds'] >= 120
                  and len(phases(ev, 'ready')) == len(phases(ev, 'stopped')) == 3
                  and one(ev, 'passed')['goal'] == n and free > 0,
                  dict(detail, queries=soak['queries'], p95_ms=round(soak['p95_ms'], 3)))
        else:
            error = one(ev, 'disk_error')
            check('disk_full_recovery', ok and error['occurrences'] > 0 and ev.index(error)
                  < ev.index(one(ev, 'reclaimed')) < ev.index(full[0]), detail)
