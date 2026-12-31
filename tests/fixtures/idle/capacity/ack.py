from pathlib import Path as P
import json,os,sys,time,subprocess as sp,shutil,hashlib,threading,traceback
from fs import space, limit_service
assert __debug__
root=P(__file__).resolve().parent
os.chdir(root)
os.umask(0o077)
pub=(root.parents[3]/'out/milvus.run').resolve(strict=True)
info=json.loads((root.parent/'verified.json').read_text())
def sha(p):
 with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
assert sha(pub)==info['release']
img='sha256:b5f62925bd0f63f48cc8acd5e87d0c3a07e2f229cd2fb0a9586e68ed17f45ee3'
usr=f'{os.getuid()}:{os.getgid()}'
venv=(root.parent/'.venv').resolve(strict=True);py=venv.joinpath('bin/python').resolve().parents[1]
clock=time.monotonic
tag,cpus,client,dim,mode,plan=sys.argv[1:]
assert tag.isalnum() and cpus.isdigit() and client.isdigit() and cpus!=client
dim=int(dim)
plan=list(map(int,plan.split(',')))
loc=root/'runs'/tag;loc.mkdir()
def docker(*args,timeout=120):
 p=sp.run(['docker',*args],capture_output=True,text=True,timeout=timeout)
 if p.returncode:
  print('docker',p.returncode,p.stdout[-250:],p.stderr[-450:],flush=True)
  raise RuntimeError('docker exit '+str(p.returncode))
 return p.stdout.strip()
def cli(*args,timeout=120):
 return docker('exec',cid,*args,timeout=timeout)
def read(name):return (cg/('memory.'+name)).read_text().strip()
def metric():
 s=dict(k.split()for k in read('stat').splitlines())
 return dict(at=round(clock()-begin,3),free=shutil.disk_usage(w).free,peak=int(read('max_usage_in_bytes')),usage=int(read('usage_in_bytes')),anon=int(s['rss']),cache=int(s['cache']),faults=int(s['pgmajfault']),swap=int(s.get('swap',0)),oom=int(dict(k.split() for k in read('oom_control').splitlines())['oom_kill']))
def emit(stage,**kw):
 r=dict(phase=stage,**metric(),**kw)
 with (loc/'events.jsonl').open('a')as f:print(json.dumps(r),file=f)
 print(stage,round(r['at'],1),'free',round(r['free']/2**20,2),'rss',round(r['anon']/2**20,1),'oom',r['oom'],str(kw)[:220],flush=True)
 return r
def monitor():
 with (loc/'resource.jsonl').open('x')as f:
  while not shutdown.is_set():
   print(json.dumps(metric()),file=f,flush=True)
   shutdown.wait(.2)
def start():
 t=clock();cli('./milvus',timeout=135)
 a=json.loads(cli('./milvus','status','--json'))
 assert a['ready'] and a['version']=='3.0.8'
 emit('ready',ready_s=clock()-t)
def stop():
 t=clock();cli('./milvus','stop',timeout=105)
 assert not json.loads(cli('./milvus','status','--json'))['ready']
 emit('stopped',stop_s=clock()-t)
def runclient(cmd,prev,goal,duration,timeout):
 cname='ccap'+cid[:18]
 args=['docker','run','--rm','--name',cname,'--network','container:'+cid,'--read-only','--user',usr,'--cpuset-cpus',client,'--cap-drop=ALL','-v',f'{py}:/opt/py:ro','-v',f'{venv}/lib/python3.11/site-packages:/opt/pk:ro','-v',f"{root}/flat_client.py:/client.py:ro" if cmd=="write" else f"{root}/ack_client.py:/client.py:ro",'-e','PYTHONPATH=/opt/pk','-e','OPENBLAS_NUM_THREADS=1','--entrypoint','/opt/py/bin/python3.11',img,'-Bu','/client.py',cmd,str(dim),str(prev),str(goal),str(duration)]
 p=sp.Popen(args,stdout=sp.PIPE,stderr=sp.STDOUT,text=True)
 timed=threading.Event()
 def abort():
  timed.set()
  sp.run(['docker','rm','-f',cname],capture_output=True,timeout=20)
 timer=threading.Timer(timeout,abort);timer.start()
 try:
  state=None
  for l in p.stdout:
   if l.startswith('C2 '):
    obj=json.loads(l[3:]);state=obj.pop('event');emit(state,**obj)
    if state=="confirmed_before":drive.hold(sys.modules[__name__])
   else:
    with (loc/'error.log').open('a')as f:f.write(l)
  assert p.wait(timeout=30)==0 and state=='checked' and not timed.is_set(), (state,cmd,p.returncode,timed.is_set())
 finally:
  timer.cancel()
  if p.poll()is None:abort();p.wait(timeout=25)
begin=clock()
with space()as w:
 (w/'tmp').mkdir();(w/'home').mkdir()
 env=[] if mode!='serial' else ['-e','MILVUS_LOCAL_INSTALL_THREADS=1']
 cid=docker('run','--detach','--network','none','--read-only','--user',usr,'--cap-drop=ALL','--memory','512m','--memory-swap','512m','--cpuset-cpus',cpus,'--ulimit','core=0','-v',f'{pub}:/src:ro','-v',f'{w}:/work:rw','-v',f'{w}/tmp:/tmp:rw','-w','/work','-e','HOME=/work/home','-e','TMPDIR=/tmp','-e','MILVUS_LOCAL_HOME=/work/db',*env,'--entrypoint','/bin/sleep',img,'5400')
 cg=P('/sys/fs/cgroup/memory/docker')/cid
 shutdown=threading.Event();watch=threading.Thread(target=monitor,daemon=True)
 try:
  assert int(read('limit_in_bytes'))==int(read('memsw.limit_in_bytes'))==512*2**20
  assert cli('sh','-c',"awk '/Cpus_allowed_list/{print $2}' /proc/self/status")==cpus
  assert cli('stat','-c','%d','/work')==cli('stat','-c','%d','/tmp')
  emit('init',tag=tag,cpus=cpus,client=client,mem=512,dim=dim,mode=mode,plan=plan,device_bytes=2**30,fs_bytes=shutil.disk_usage(w).total,package=info['release'],engine=info['engine'])
  limit_service(docker, cid, read, emit)
  watch.start()
  cli('cp','/src','/work/setup');assert sha(w/'setup')==info['release']
  emit('downloaded')
  t=clock();cli('./setup','/work/milvus',timeout=180)
  emit('extracted',seconds=clock()-t)
  assert sha(w/'milvus')==info['engine']
  cli('rm','/work/setup')
  start()
  for i in range(300):
   if (root/'drive.py').is_file():break
   time.sleep(1)
  import ack_drive as drive
  drive.run(sys.modules[__name__])
  emit('complete')
 except Exception as e:
  traceback.print_exc()
  try:
   log=w/'db/logs/milvus.log'
   b=log.read_bytes().lower() if log.is_file()else b''
   emit('failed',error=type(e).__name__,signals={k:b.count(k.encode())for k in ('no space left','out of memory','resource exhausted','disk quota','fatal','panic:','killed')})
  except Exception:pass
  raise
 finally:
  shutdown.set()
  if watch.is_alive():watch.join(3)
  docker('rm','-f',cid)
