from common import *
import secrets,signal
os.umask(0o077)
signal.signal(signal.SIGTERM,lambda *_:sys.exit(143))
work=Path.cwd()
assert work.parent==here and work.name.startswith('run-')
events=[json.loads(l)for l in Path('events.jsonl').read_text().splitlines()]
assert any(e['phase']=='source_stopped' and e['local_offline'] and e['s3_offline']for e in events)
checktool()
def docker(*args,stdin=None,timeout=180):
 return subprocess.run(['docker',*args],input=stdin,capture_output=True,text=True,timeout=timeout,check=True).stdout.strip()
assert not os.getenv('DOCKER_HOST')and docker('context','inspect','--format','{{.Endpoints.docker.Host}}')=='unix:///var/run/docker.sock'
images={ref:docker('image','inspect','--format','{{.Id}}',ref)for ref in (targets.MILVUS,targets.ETCD,targets.MINIO)}
emit(phase='target_check',images=images,compose=docker('compose','version','--short'),docker=docker('version','--format','{{.Server.Version}}'))
def fresh(fmt):
 project='milvus-c2-replay-'+secrets.token_hex(9)
 key='test'+secrets.token_hex(8);secret=secrets.token_hex(20)
 entry,spec=targets.services(key,secret)
 for keyname in ('MQ_TYPE','WOODPECKER_STORAGE_TYPE'):del spec[entry]['environment'][keyname]
 spec[entry]['environment']['AWS_EC2_METADATA_DISABLED']='true'
 spec['minio']['environment']['MINIO_UPDATE']='off'
 assert entry=='standalone'and spec[entry]['mem_limit']=='4g'and spec[entry]['cpus']==2 and set(spec)=={entry,'minio','etcd'}
 assert all(not s.get('volumes') and all(p.startswith('127.0.0.1::')for p in s.get('ports',[]))for s in spec.values())
 def compose(*args):return docker('compose','--project-name',project,'-f','-',*args,stdin=json.dumps({'services':spec}))
 def resources():
  opts=['--filter','label=com.docker.compose.project='+project,'-q']
  return [docker('container','ls','-a',*opts),docker('network','ls',*opts),docker('volume','ls',*opts)]
 def addr(service,port):
  s=compose('port',service,str(port));assert s.startswith('127.0.0.1:') and s[10:].isdigit()
  return s
 assert not any(resources())
 Path('active-project').write_text(project)
 try:
  stage('compose-up-'+fmt);compose('up','-d','--pull','never','--no-build')
  nodes=compose('ps','-q').splitlines()
  assert len(nodes)==3
  node=compose('ps','-q',entry)
  assert int(docker('inspect','--format','{{.HostConfig.Memory}}',node))==4*2**30
  assert int(docker('inspect','--format','{{.HostConfig.NanoCpus}}',node))==2*10**9
  assert not any(json.loads(docker('inspect','--format','{{json .Mounts}}',c)) and any(x['Type']=='bind' for x in json.loads(docker('inspect','--format','{{json .Mounts}}',c)))for c in nodes)
  uri='http://'+addr(entry,19530);s3=addr('minio',9000)
  stage('ready-'+fmt)
  for _ in range(150):
   try:
    assert suite.post(uri,'collections/list',timeout=3)==[]
    break
   except (OSError,RuntimeError):time.sleep(1)
  else:raise TimeoutError('target readiness')
  assert '[configKey=mqtype] [value=rocksmq]' in compose('logs','--no-color',entry)
  store=Minio(s3,access_key=key,secret_key=secret,secure=False,region='us-east-1')
  assert store.bucket_exists(targets.BUCKET)
  emit(phase='target_ready',mode=fmt,loopback=True,empty=True,fresh=True,mem_bytes=4*2**30,cpus=2,containers=3,mq='rocksmq',host_binds=0)
  with contextlib.closing(MilvusClient(uri,timeout=120))as db:
   assert db.get_server_version()=='3.0.8'and not db.list_collections()
   snapshot=fmt=='snapshot'
   name=checkarchive(work/('snapshots'if snapshot else'disk'),fmt)
   dst=portable.s3(int(s3[10:]),targets.BUCKET,key,secret)
   cfg=portable.config(urlsplit(uri).port,dst,dict(dst,rootPath='backup')if snapshot else portable.disk(work))
   strategy='restore_snap' if snapshot else 'merged_seg'
   stage('restore-'+fmt)
   start=time.monotonic()
   if snapshot:portable.stage(work,store,targets.BUCKET,name)
   portable.command(work,cfg,'restore','-n',name,'--strategy',strategy,*([] if snapshot else ['--rebuild_index']))
   emit(phase='restored',format=fmt,strategy=strategy,rebuild_index=not snapshot,seconds=round(time.monotonic()-start,2))
   stage('verify-'+fmt)
   verify(db,json.loads(Path('state.json').read_text()),fmt)
   assert checkarchive(work/('snapshots'if snapshot else'disk'),fmt)==name
   portable.verify(db,'',json.loads(Path('state.json').read_text())['auto'])
   emit(phase='postcheck',mode=fmt,auto_id_new_unique=True,hashes_still_valid=True)
 finally:
  compose('down','--volumes','--timeout','20')
  assert not any(resources())
  Path('active-project').unlink()
  emit(phase='project_removed',mode=fmt,containers=0,volumes=0,networks=0)
for fmt in ('snapshot','binlog'):
 if len(sys.argv)==1 or fmt in sys.argv[1:]:fresh(fmt)
stage('complete')
