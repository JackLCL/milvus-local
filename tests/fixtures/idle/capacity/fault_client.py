from pymilvus import MilvusClient,DataType
import numpy as np,sys,time,hashlib,json,math
assert __debug__
op=sys.argv[1];dim,prev,goal,duration=map(int,sys.argv[2:])
clock=time.monotonic
def event(evt,**kw):print('C2 '+json.dumps(dict(event=evt,goal=goal,prev=prev,op=op,**kw)),flush=True)
c=MilvusClient('http://127.0.0.1:19530',timeout=40)
name='Capacity'
# Stable prefixes across rungs. All vectors float32, unit length and fixed per dimension.
def vectors(seed,n):
 a=np.random.default_rng(seed).standard_normal((n,dim),dtype=np.float32)
 a/=np.linalg.norm(a,axis=1)[:,None]
 return a
x=vectors(42000+dim,goal)
def count(n):
 v=c.query(name,filter='',output_fields=['count(*)'],consistency_level='Strong',timeout=30)
 assert int(next(iter(v[0].values())))==n, (v,n)
def index_ok():
 z=c.describe_index(name,index_name='idx',timeout=35)
 if z is None:return False
 assert z.get('index_type')=='FLAT' and z.get('metric_type')=='COSINE' and z.get('field_name')=='vector',z
 assert not z['state'].lower().startswith('fail'),z
 return z['state']=='Finished' and z['indexed_rows']==goal and z['total_rows']==goal and z['pending_index_rows']==0
def verify_index(deadline):
 t=clock()
 while not index_ok():
  assert clock()-t<deadline, c.describe_index(name,index_name='idx')
  time.sleep(1)
 event('indexed',indexed=goal,pending=0,seconds=clock()-t)
def readback(full):
 if full:ids=list(range(goal))
 else:ids=sorted(set(np.linspace(0,goal-1,min(goal,129),dtype=int).tolist()+[max(0,prev-1),min(prev,goal-1)]))
 h=hashlib.sha256()
 for b in range(0,len(ids),384):
  want=ids[b:b+384]
  result=c.get(name,ids=want,output_fields=['vector'],consistency_level='Strong',timeout=35)
  assert sorted(int(z['id'])for z in result)==want
  rows=np.asarray([r['vector']for r in sorted(result,key=lambda r:int(r['id']))],dtype=np.float32)
  assert np.array_equal(rows,x[want])
  h.update(rows.tobytes())
 event('data_check',checked=len(ids),digest=h.hexdigest())
def search(q):
 a=c.search(name,[q.tolist()],limit=10,consistency_level='Strong',search_params={'metric_type':'COSINE','params':{}},timeout=20)[0]
 ids=[int(z['id']) for z in a]
 assert len(ids)==len(set(ids))==10 and min(ids)>=0 and max(ids)<goal
 values=np.asarray([z['distance']for z in a])
 assert np.isfinite(values).all() and np.allclose(values,x[ids]@q,atol=0.0001,rtol=0.0005)
 return ids
if op=='write':
 if not prev:
  assert c.list_collections()==[]
  s=c.create_schema(auto_id=False,enable_dynamic_field=False)
  s.add_field('id',datatype=DataType.INT64,is_primary=True)
  s.add_field('vector',datatype=DataType.FLOAT_VECTOR,dim=dim)
  c.create_collection(name,schema=s,consistency_level='Strong',num_shards=1,timeout=60)
 else:count(prev)
 event('begin_insert')
 t=clock()
 for n in range(prev,goal,200):
  end=min(n+200,goal)
  result=c.insert(name,[{'id':i,'vector':x[i].tolist()}for i in range(n,end)],timeout=40)
  assert result['insert_count']==end-n
  if (end-prev)%4000==0 or end==goal:event('ack',rows=end)
 event('inserted',seconds=clock()-t)
 t=clock();c.flush(name,timeout=90);event('flushed',seconds=clock()-t)
 if not prev:
  p=c.prepare_index_params()
  p.add_index(field_name='vector',index_name='idx',index_type='FLAT',metric_type='COSINE',params={})
  c.create_index(name,p,sync=False,timeout=40)
 verify_index(700)
 time.sleep(1.5)
else:verify_index(180)
t=clock()
c.load_collection(name,timeout=125)
event('loaded',seconds=clock()-t)
count(goal)
readback(op=='soak' or op=='audit')
sample=vectors(81000+dim,32)
gt=np.argpartition(-(sample@x.T),9,axis=1)[:,:10]
recall=sum(len(set(search(q))&set(want.tolist()))for q,want in zip(sample,gt))/320
event('quality',recall_at_10=recall)
t=clock();lat=[];hits=0;checks=0
rng=np.random.default_rng(105)
while len(lat)<50 or clock()-t<duration:
 i=int(rng.integers(0,goal))
 begin=clock();hits+=int(search(x[i])[0]==i);lat.append((clock()-begin)*1e3)
 if len(lat)%50==0:count(goal);checks+=1
 if duration>=10:time.sleep(max(0,0.05-(clock()-begin)))
count(goal)
assert index_ok()
c.close()
event('checked',seconds=clock()-t,queries=len(lat),self_hits=hits,counts=checks+2,p50_ms=float(np.median(lat)),p95_ms=float(np.percentile(lat,95)),p99_ms=float(np.percentile(lat,99)),worst_ms=max(lat))
