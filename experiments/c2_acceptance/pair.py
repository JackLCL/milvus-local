"""Run identical black-box scenarios in a temporary Local namespace and fresh Compose."""
from pathlib import Path as P
import contextlib, json, os, socket, subprocess, sys, tempfile, importlib, traceback, time
from urllib.parse import urlsplit
from pymilvus import MilvusClient
L=P(__file__).resolve().parents[2]
EXECUTABLE=L/'out/milvus'
sys.path.insert(0,str(L/'tests/sdk'))
import targets

def save(p,x):
    p.write_text(json.dumps(x,sort_keys=True,ensure_ascii=False,indent=2)+'\n')

@contextlib.contextmanager
def instance(kind,out):
    if kind=='local':
        assert os.getpid()==1 and {i[1] for i in socket.if_nameindex()}=={'lo'}
        with tempfile.TemporaryDirectory(dir=out) as home:
            env=dict(HOME=home,TMPDIR=home,PATH='/usr/bin:/bin',GOMAXPROCS='2',OMP_NUM_THREADS='2')
            def run(*cmd):
                return json.loads(subprocess.check_output([EXECUTABLE,*cmd,'--json'],cwd=home,env=env,timeout=135))
            a=run()
            try:
                assert a['ready'] and run()['pid']==a['pid']==run('status')['pid']
                assert a['uri']=='http://127.0.0.1:19530'
                yield a['uri']
                assert run('status')['pid']==a['pid']
            finally:
                assert not run('stop')['ready']
    else:
        assert kind=='compose'
        default=targets.services
        def offline(key,secret):
            entry,s=default(key,secret)
            s[entry]['environment']['AWS_EC2_METADATA_DISABLED']='true'
            s['minio']['environment']['MINIO_UPDATE']='off'
            return entry,s
        targets.services=offline
        with targets.target(default_mq=True) as (uri,_):
            assert urlsplit(uri).hostname=='127.0.0.1'
            yield uri

def main():
    assert __debug__
    module,kind,folder=sys.argv[1:]
    out=P(folder).resolve()
    test=importlib.import_module(module)
    data={}
    def record(key,**row):
        assert key not in data,key
        data[key]=row
        with (out/(kind+'.jsonl')).open('a')as f:
            print(json.dumps(dict(case=key,**row),ensure_ascii=False),file=f)
    with instance(kind,out)as uri:
        with contextlib.closing(MilvusClient(uri,timeout=30))as c:
            assert c.get_server_version()=='3.0.8' and not c.list_collections()
            test.run(uri,c,record)
            assert c.get_server_version()=='3.0.8'
    save(out/(kind+'.json'),data)
    print(kind,len(data),flush=True)
if __name__=='__main__':main()
