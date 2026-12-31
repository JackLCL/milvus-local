"""Exercise the v3.0.8 single-bucket export and external restore workflow."""
import json
import sys
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import grpc
from pymilvus import MilvusClient
from pymilvus.grpc_gen import milvus_pb2 as m
from pymilvus.grpc_gen.milvus_pb2_grpc import MilvusServiceStub

from admin.check import private_local, private_compose, suite, targets
from compare import differences
from pair import save

SCOPES = {
    'ExportSnapshot': 'Real flushed collection, relative prefix in the fresh instance bucket',
    'GetExportSnapshotState': 'Poll to completion and verify a positive size metadata object',
    'RestoreExternalSnapshot': 'Restore the exported metadata URI as a second collection, load and verify data',
}


def run(c, rpc, store, mode, record):
    src, snap, dst = 'ExportProbe', 'initial', 'RestoredProbe'
    prefix = 'exportprobe'
    bucket = targets.BUCKET
    assert not list(store.list_objects(bucket, prefix=prefix + '/', recursive=True))
    rows = [{'id': i, 'vector': [float(i), 1.], 'note': f'n{i}'} for i in range(1, 13)]
    c.create_collection(src, dimension=2, num_shards=1, consistency_level='Strong')
    c.insert(src, rows)
    c.flush(src)
    c.create_snapshot(snap, src, timeout=35)
    c.insert(src, {'id': 99, 'vector': [1., 2.], 'note': 'after'})
    res = rpc.ExportSnapshot(m.ExportSnapshotRequest(db_name='default', collection_name=src,
                            name=snap, target_s3_path=prefix), timeout=25)
    print('export', res)
    record('ExportSnapshot', code=res.status.code, met=res.status.code == 0 and res.job_id > 0)
    if res.status.code or not res.job_id:
        return
    for _ in range(90):
        status = rpc.GetExportSnapshotState(m.GetExportSnapshotStateRequest(job_id=res.job_id), timeout=15)
        info = status.info
        if status.status.code or info.state in (m.ExportSnapshotFailed, m.ExportSnapshotCompleted):
            break
        time.sleep(.5)
    print('state', status)
    if status.status.code or info.state != m.ExportSnapshotCompleted:
        record('GetExportSnapshotState', code=status.status.code, state=info.state, met=False)
        return
    # Accept only this ephemeral instance's object store, never an arbitrary URI.
    u = urlsplit(info.snapshot_metadata_uri)
    endpoint = store._base_url.host if mode == 'local' else 'minio:9000'
    assert u.scheme == 'minio' and u.netloc == endpoint and not u.query and not u.fragment, (u, endpoint)
    assert u.path.startswith('/'+bucket+'/'+prefix+'/') and '..' not in u.path
    obj = store.stat_object(bucket, u.path[len(bucket)+2:])
    valid = (info.job_id == res.job_id and info.snapshot_name == snap and info.progress == 100
             and info.db_name == 'default' and info.collection_name == src
             and info.total_bytes > 0 and info.total_files == info.copied_files > 0 and obj.size > 0)
    record('GetExportSnapshotState', code=status.status.code, progress=info.progress,
           state=m.ExportSnapshotState.Name(info.state), files=info.total_files,
           copied=info.copied_files, metadata_present=obj.size > 0, met=valid)
    restore = rpc.RestoreExternalSnapshot(m.RestoreExternalSnapshotRequest(
        db_name='default', target_collection_name=dst, snapshot_metadata_uri=info.snapshot_metadata_uri), timeout=35)
    print('restore', restore)
    if restore.status.code or not restore.job_id:
        record('RestoreExternalSnapshot', code=restore.status.code, met=False)
        return
    suite.wait_restore(c, restore.job_id)
    c.load_collection(dst, timeout=35)
    def read(name):
        result = c.query(name, filter='id>0', output_fields=['id','note','vector'], consistency_level='Strong')
        return sorted([(int(r['id']), r['note'], list(r['vector'])) for r in result])
    expected = [(r['id'],r['note'],r['vector']) for r in rows]
    actual = read(dst)
    current = read(src)
    assert current == expected + [(99, 'after', [1., 2.])]
    record('RestoreExternalSnapshot', code=restore.status.code, restored=len(actual),
           source=len(current), rows_equal=actual == expected, met=actual == expected)


if __name__ == '__main__':
    mode, path = sys.argv[1:]
    out = Path(path)
    if mode == 'compare':
        left, right = [json.loads((out / (s + '.json')).read_text()) for s in ('local', 'compose')]
        diff = differences(left, right, set(SCOPES))
        cases = {k: dict(scope=v, local=left.get(k), compose=right.get(k)) for k, v in SCOPES.items()}
        review = dict(version='3.0.8', expected=len(cases), matched=len(set(cases)-set(diff)),
                      cases=cases, diff=diff)
        save(out / 'diff.json', diff)
        save(out / 'summary.json', review)
        print('export', review['matched'], '/', review['expected'], 'differences', sorted(diff))
        sys.exit(int(bool(diff)))
    assert mode in ('local', 'compose')
    fixture = private_local(out) if mode == 'local' else private_compose()
    data = {}
    def record(k, **row):
        data[k] = row
        with (out / (mode+'.jsonl')).open('a') as f:
            print(json.dumps(dict(case=k, **row)), file=f)
    with fixture as (uri, store):
        assert uri.startswith('http://127.0.0.1:')
        with closing(MilvusClient(uri, timeout=25)) as c, grpc.insecure_channel(uri[7:]) as ch:
            assert c.get_server_version() == '3.0.8' and not c.list_collections()
            run(c, MilvusServiceStub(ch), store, mode, record)
    save(out / (mode + '.json'), data)
