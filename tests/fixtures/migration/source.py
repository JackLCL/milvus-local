from common import *
import secrets
os.umask(0o077)
assert os.getpid()==1 and set(k for i,k in socket.if_nameindex())=={'lo'}
stage('source-check')
exe=Path(sys.argv[1]).resolve()
checksum=digest(exe)
assert checksum==json.loads((exe.parent/'manifest.json').read_text())['sha256']
emit(phase='source_check',sha256=checksum,source_bytes=exe.stat().st_size,backup_version='0.6.4',backup_sha256=checktool(),
     pymilvus=__version__ if '__version__'in globals() else __import__('pymilvus').__version__,source_network='private-lo')
work=Path.cwd()
home=work/'local'
with socket.socket()as s:
 s.bind(('127.0.0.1',0));port=s.getsockname()[1]
env=dict(os.environ,MILVUS_LOCAL_HOME=str(home),MILVUS_LOCAL_PORT=str(port),MILVUS_LOCAL_LINGUA_URL=(root/'out/compact-v2/lingua-3.0.8-amd64.bin').as_uri())
def cli(*args):
 p=subprocess.run([exe,*args,'--json'],capture_output=True,env=env,timeout=160)
 if p.returncode:raise RuntimeError('private command failed')
 return json.loads(p.stdout)
def backup(fmt,settings,proc):
 stage('backup-'+fmt);begin=time.monotonic()
 prefix='local_'+secrets.token_hex(10)
 folder=work/('snapshots'if fmt=='snapshot'else'disk')
 folder.mkdir()
 storage=portable.s3(settings['s3_port'],targets.BUCKET,settings['access_key'],settings['secret_key'])
 cfg=portable.config(port,storage,dict(storage,rootPath='backup')if fmt=='snapshot'else portable.disk(work),proc['metrics_port'])
 cfg['transfer']['mode']='auto'
 portable.command(work,cfg,'create','-n',prefix,'--format',fmt)
 portable.command(work,cfg,'get','-n',prefix)
 name=prefix
 if fmt=='snapshot':
  store=Minio(f"127.0.0.1:{settings['s3_port']}",access_key=settings['access_key'],secret_key=settings['secret_key'],secure=False,region='us-east-1')
  portable.export_objects(store,targets.BUCKET,prefix,folder)
 else:
  name=prefix+'_folded'
  portable.command(work,cfg,'l0compact','-n',prefix,'-o',name)
 cfg['backup']['storage']=dict(provider='local',rootPath=str(folder))
 portable.command(work,cfg,'get','-n',name)
 files={};total=0
 for f in folder.rglob('*'):
  if f.is_file():
   b=f.read_bytes()
   assert all(settings[k].encode() not in b for k in ('access_key','secret_key'))
   files[str(f.relative_to(folder))]=hashlib.sha256(b).hexdigest();total+=len(b)
 (folder/'receipt.json').write_text(json.dumps(dict(name=name,sha256=files,format=fmt)))
 assert checkarchive(folder,fmt)==name
 emit(phase='backup',format=fmt,objects=len(files),bytes=total,seconds=round(time.monotonic()-begin,2),verified_hashes=True,
      l0compact=fmt=='binlog',archived_source_credentials=False,pause_gc=True)
try:
 stage('local-start')
 r=cli();uri=r['uri']
 assert r['ready'] and uri==f'http://127.0.0.1:{port}' and r['version']=='3.0.8' and cli('status')['pid']==r['pid']
 assert str(exe) in Path('/proc',str(r['pid']),'maps').read_text()
 settings=json.loads((home/'data/instance.json').read_text())
 proc=json.loads((home/'run/process.json').read_text())
 assert settings['port']==port and proc['pid']==r['pid']
 stage('seed')
 with contextlib.closing(MilvusClient(uri,timeout=120))as db:
  suite.write(db,uri)
  ds.seed(db,vectors(seed=True))
  state=dict(notes=suite.rows(db,suite.NOTES),auto=suite.rows(db,suite.AUTO))
  verify(db,state,'source')
  Path('state.json').write_text(json.dumps(state))
 for fmt in ('snapshot','binlog'):backup(fmt,settings,proc)
 stage('late-row')
 with contextlib.closing(MilvusClient(uri,timeout=90))as db:
  added=[dict(id=ds.ROWS,title='after backup',team='_default',revision=2,vector=vectors()[0].tolist())]
  db.insert(ds.COL,added,timeout=60);db.flush(ds.COL,timeout=120)
  assert ds.count(db,ds.COL)==ds.ROWS-len(ds.DELETES)+1
finally:
 if (home/'run/process.json').exists():cli('stop')
assert cli('status')['status']=='stopped'
for p in (port,settings['s3_port']):
 with socket.socket()as s:
  s.settimeout(2);assert s.connect_ex(('127.0.0.1',p))!=0
emit(phase='source_stopped',local_offline=True,s3_offline=True,inserted_after_backup=1)
