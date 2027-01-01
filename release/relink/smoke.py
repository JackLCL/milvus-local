import http.client,json,socket,subprocess,os,sys
if not __debug__:raise ValueError("Do not run with -O")
assert os.path.abspath(os.getcwd())==os.environ['HOME'] and not os.listdir('.')
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port=sock.getsockname()[1]
os.environ['MILVUS_LOCAL_PORT']=str(port)
def cli(*args):
    p=subprocess.run([sys.argv[1],*args,'--json'],capture_output=True,text=True,timeout=90)
    if p.returncode: raise RuntimeError((p.returncode,p.stdout[-500:],p.stderr[-200:]))
    return json.loads(p.stdout)
def api(route,**data):
    data['collectionName']='relinked'
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=45)
    try:
        c.request('POST','/v2/vectordb/'+route,json.dumps(data),{'Content-Type':'application/json'})
        r=c.getresponse();d=json.loads(r.read())
        assert r.status==200 and d['code']==0,(r.status,d)
        return d['data']
    finally:c.close()
try:
    info=cli()
    assert info['ready'] and info['uri']==f'http://127.0.0.1:{port}' and info['local_version']=='3.0.8-local.2'
    api('collections/create',dimension=4,autoID=False,metricType='COSINE',consistencyLevel='Strong')
    rows=[{'id':i+1,'vector':[float(i==j) for j in range(4)]} for i in range(3)]
    assert api('entities/insert',data=rows)['insertCount']==3
    hits=api('entities/search',data=[rows[0]['vector']],limit=1,consistencyLevel='Strong')
    assert len(hits)==1 and int(hits[0]['id'])==1
    print(info['local_version'],'loopback client, inserted 3, top-1 = 1')
finally:
    assert cli('stop')['status']=='stopped'
    print('Stopped')
