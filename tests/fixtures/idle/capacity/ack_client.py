from pymilvus import MilvusClient
import numpy as np,sys,json,time,hashlib
op=sys.argv[1];dim,prev,n,duration=map(int,sys.argv[2:])
x=np.random.default_rng(42000+dim).standard_normal((n+200,dim),dtype=np.float32);x/=np.linalg.norm(x,axis=1)[:,None]
def ev(name,**kw):print('C2 '+json.dumps(dict(event=name,goal=n,op=op,**kw)),flush=True)
c=MilvusClient('http://127.0.0.1:19530',timeout=35)
col='Capacity'
def write(b,t):
 v=c.insert(col,[dict(id=i,vector=x[i].tolist())for i in range(b,b+200)],timeout=t)
 assert v['insert_count']==200
if op=='fault':
 for b in range(prev,n,200):write(b,15)
 ev('confirmed_before',count=n,unflushed=n-prev)
 time.sleep(.8)
 try:write(n,6)
 except Exception as exc:
  if isinstance(exc,AssertionError): raise
  ev('outcome',ack=False,exception=type(exc).__name__,code=str(getattr(exc,'code',''))[:12])
 else:ev('outcome',ack=True)
else:
 assert op=='postcheck'
 c.load_collection(col,timeout=60)
 def count():return int(next(iter(c.query(col,filter='',output_fields=['count(*)'],consistency_level='Strong',timeout=30)[0].values())))
 total=count();h=hashlib.sha256()
 for i in range(0,n,200):
  ids=list(range(i,min(i+200,n)))
  got=sorted(c.get(col,ids=ids,output_fields=['vector'],consistency_level='Strong',timeout=30),key=lambda r:int(r['id']))
  assert [int(z['id'])for z in got]==ids
  v=np.array([z['vector']for z in got],dtype=np.float32)
  assert np.array_equal(v,x[ids]);h.update(v.tobytes())
 rest=c.get(col,ids=list(range(n,n+200)),output_fields=['vector'],consistency_level='Strong',timeout=30)
 assert all(np.array_equal(np.asarray(z['vector'],dtype=np.float32),x[int(z['id'])])for z in rest)and total==n+len(rest)
 ev('postcheck',confirmed_exact=n,digest=h.hexdigest(),additional_rows=len(rest),total=total)
 c.flush(col,timeout=70)
c.close()
ev('checked')
