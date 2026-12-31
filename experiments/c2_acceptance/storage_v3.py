"""Optional upstream Storage V3 profile. The default suite runs separately."""
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch
from pymilvus import DataType, Function, FunctionType, MilvusClient, MilvusException

from admin import check
from pair import save, targets


@contextlib.contextmanager
def local(out):
    assert os.getpid() == 1
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        env = dict(HOME=tmp, TMPDIR=tmp, PATH='/usr/bin:/bin', OMP_NUM_THREADS='2', GOMAXPROCS='2')
        def cli(*args):
            return json.loads(subprocess.check_output(
                [check.BINARY, *args, '--json'], cwd=tmp, env=env, timeout=125))
        cli('status')
        root = Path(tmp) / '.milvus'
        config = root / 'current/configs/user.yaml'
        assert config.resolve().is_relative_to(root) and (not config.exists() or not config.read_text().strip())
        config.write_text('common:\n  storage:\n    useLoonFFI: true\ndataCoord:\n  compaction:\n    bumpSchemaVersion:\n      enabled: true\n')
        try:
            ready = cli()
            assert ready['ready'] and ready['uri'] == 'http://127.0.0.1:19530'
            yield ready['uri']
        finally:
            cli('stop')


@contextlib.contextmanager
def compose():
    base = targets.services
    def services(key, secret):
        entry, conf = base(key, secret)
        conf[entry]['environment']['COMMON_STORAGE_USELOONFFI'] = 'true'
        conf[entry]['environment']['DATACOORD_COMPACTION_BUMPSCHEMAVERSION_ENABLED'] = 'true'
        return entry, conf
    with patch.object(targets, 'services', services), check.private_compose() as (uri, _):
        yield uri


def scenario(c, result):
    name = 'evolve_extra'
    schema = c.create_schema(auto_id=False, enable_dynamic_field=False)
    schema.add_field('id', DataType.INT64, is_primary=True)
    schema.add_field('vector', DataType.FLOAT_VECTOR, dim=4)
    schema.add_field('text', DataType.VARCHAR, max_length=96, enable_analyzer=True)
    c.create_collection(name, schema=schema)
    result['create'] = name in c.list_collections()
    func = Function('bm25', FunctionType.BM25, ['text'], ['sparse'])
    field = c.create_field_schema('sparse', DataType.SPARSE_FLOAT_VECTOR)
    indexes = c.prepare_index_params()
    indexes.add_index('sparse', index_name='sparse_idx', index_type='SPARSE_INVERTED_INDEX', metric_type='BM25')
    c.add_function_field(name, field, func, indexes, timeout=60)
    result['add'] = 'sparse' in [v['name'] for v in c.describe_collection(name)['fields']]
    c.drop_function_field(name, 'bm25', timeout=60)
    result['drop'] = 'sparse' not in [v['name'] for v in c.describe_collection(name)['fields']]
    result['write'] = c.insert(name, [dict(id=1, vector=[1.,0.,0.,0.], text='winter')])['insert_count'] == 1
    c.flush(name, timeout=60)
    index = c.prepare_index_params()
    index.add_index('vector', index_type='FLAT', metric_type='L2')
    c.create_index(name, index, timeout=60)
    c.load_collection(name, timeout=60)
    result['read'] = c.query(name, filter='id == 1', output_fields=['text'], consistency_level='Strong')[0]['text'] == 'winter'
    c.drop_collection(name)


if __name__ == '__main__':
    side, output = sys.argv[1:]
    out = Path(output)
    result = {}
    with local(out) if side == 'local' else compose() as uri:
        with contextlib.closing(MilvusClient(uri, timeout=60)) as c:
            assert c.get_server_version() == '3.0.8'
            try:
                scenario(c, result)
            except MilvusException as exc:
                result['error'] = exc.code
                print(str(exc)[:480])
            assert c.get_server_version() == '3.0.8'
    save(out/(side+'.json'), result)
