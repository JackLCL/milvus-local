from pathlib import Path as P
import subprocess as sp,sys,time,os,json,signal,hashlib,asyncio
here=P(__file__).resolve().parent;os.chdir(here);L=here.parents[2]
assert os.getpid()==1 and __debug__ and os.getenv("TEST_ONLY")=="yes"
os.environ.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",NO_PROXY='localhost,127.0.0.1',no_proxy='localhost,127.0.0.1')
sys.path[:0]=[str(L/'benchmark'),str(L/'tests/sdk')]
import field_matrix as fm,suite,pymilvus
from pymilvus import MilvusClient
os.umask(0o077)
base,other,id=sys.argv[1:4]
wd=here/'cases'/id;wd.mkdir(parents=True)
home=wd/'instance';os.environ.update(HOME=str(wd),MILVUS_LOCAL_HOME=str(home))
ref=json.loads((here/"compose-fields.json").read_text())
assert len(ref)==5
def say(**d):
 print(json.dumps(d,ensure_ascii=False),flush=True)
 with (wd/'events.jsonl').open('a')as f:print(json.dumps(d,ensure_ascii=False),file=f)
def call(s,*args):
 p=sp.run([here/s/'milvus',*args,'--json'],capture_output=True,timeout=150)
 if p.returncode:print(p.stdout[-1200:],p.stderr[-1200:]);p.check_returncode()
 return json.loads(p.stdout)
def checkpid(s,pid):
 assert pid>1
 maps=P('/proc',str(pid),'maps').read_text()
 assert str((here/s/'milvus').resolve())in maps
 procs=[p.name for p in P('/proc').glob('[0-9]*') if (p/'exe').exists()]
 assert set(procs)=={'1',str(pid)},procs
def start(s):
 t=time.monotonic();r=call(s);dt=time.monotonic()-t
 assert r['ready'] and r['version']=='3.0.8' and r['uri']=='http://127.0.0.1:19530' and P(r['data'])==home/'data'
 assert call(s,'status')['pid']==r['pid'] and call(s)['pid']==r['pid']
 checkpid(s,r['pid']);os.environ['MILVUS_URI']=r['uri']
 say(start=s,pid=r['pid'],ready=True,server_processes=1,repeated_start=True,elapsed_busy_s=round(dt,3))
 return r['uri'],r['pid']
def stop(s):
 assert not call(s,'stop')['ready'];say(stopped=s)
def verify(s,mode):
 uri,pid=start(s)
 write=(mode=='write')
 if s=='qa' and write:
  def rss():
   return int((P('/proc',str(pid),'status')).read_text().split('VmRSS:',1)[1].split()[0])/1024
  before=rss()
  time.sleep(19)
  after=rss()
  say(variant=s,pre_wait_rss=before,empty_wait_rss=after)
  assert after<before-70

 c=MilvusClient(uri,timeout=90)
 try:
  (suite.write if write else suite.verify)(c,uri)
  ids=[r['id']for r in suite.rows(c,suite.AUTO)]
  if write:(wd/'ids').write_text(json.dumps(ids))
  assert ids==json.loads((wd/'ids').read_text())
  say(variant=s,stage=mode,autoid=ids,rest=True,pymilvus=pymilvus.__version__)
  if write or mode=='reopen':
   sp.run(['bash',L/'tests/sdk/run.sh','clients'],check=True,timeout=210)
   say(variant=s,stage=mode,clients=['Node','Go','Java','AsyncMilvusClient'])
  suite.indexes(c,write)
  suite.text_search(c,write)
  if os.environ.get('STRICT')=='1':
   import strict
   cached=strict.check(c,write,home)
   say(variant=s,stage=mode,exact_lang_checks=True,model_files=cached,languages=['EN','ZH','FR','ES'],text_match=True)
  say(variant=s,stage=mode,index=['HNSW','IVF_FLAT'],text=['BM25','RRF','Lingua_en','Lingua_zh'])
  if write:
   suite.restore(c)
   sp.run(['bash',L/'tests/sdk/run.sh','bulk'],check=True,timeout=170)
  for n in ('local_test_from_snapshot','test_parquet'):suite.verify_notes(c,n)
  say(variant=s,stage=mode,snapshot=True,parquet=True)
  for row in fm.FIELDS:
   result=fm.check(c,'write' if write else 'read',row);assert result==ref[row[0]],(row[0],result,ref[row[0]])
   say(variant=s,stage=mode,compose_historical_match=True,**result)
  if write:
   c.create_collection('crash',dimension=4,consistency_level='Strong')
  else:
   got=c.get('crash',ids=list(range(256)),output_fields=['id','vector','v'],consistency_level='Strong',timeout=60)
   assert sorted((r['id'],r['v'],list(r['vector']))for r in got)==[(i,i+33,[1.,2.,3.,float(i)])for i in range(256)]
   say(variant=s,stage=mode,ack_recovered=len(got))
  if mode=='reopen':
   checkpid(s,pid)
   r=c.insert('crash',data=[dict(id=i,vector=[1.,2.,3.,float(i)],v=i+33)for i in range(256,512)],timeout=60)
   assert r['insert_count']==256
   os.kill(pid,signal.SIGKILL);os.waitpid(pid,0)
   say(variant=s,stage=mode,crash_after_ack=256,flush=False)
  if write:
   checkpid(s,pid)
   r=c.insert('crash',data=[dict(id=i,vector=[1.,2.,3.,float(i)],v=i+33)for i in range(256)],timeout=60)
   assert r['insert_count']==256
   os.kill(pid,signal.SIGKILL);os.waitpid(pid,0)
   say(variant=s,stage=mode,crash_after_ack=256,flush=False)
  if mode=='final':
   got=c.get('crash',ids=list(range(512)),output_fields=['id','vector','v'],consistency_level='Strong',timeout=60)
   assert sorted((r['id'],r['v'],list(r['vector']))for r in got)==[(i,i+33,[1.,2.,3.,float(i)])for i in range(512)]
   say(variant=s,stage=mode,ack_recovered_total=len(got))
 finally:c.close()
 if mode=='final':stop(s)
if os.getenv("SEED_ONLY")=="1":
 verify(base,'write')
 say(seed_ready=True)
 sys.exit(0)
for s,mode in [(base,'write'),(other,'reopen'),(base,'final')]:verify(s,mode)
say(complete=True,path=[base,other,base])
