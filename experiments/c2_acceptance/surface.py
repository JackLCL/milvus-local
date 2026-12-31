"""Inventory parity checks. A matched error only demonstrates a matching response code."""
import base64, contextlib, hashlib, json, mmap, os, re, subprocess, urllib.request, urllib.error
from pathlib import Path as P
import grpc
from google.protobuf import descriptor_pb2 as dp,descriptor_pool,message_factory,json_format
from pair import EXECUTABLE
service='milvus.proto.milvus.MilvusService'

def methods(binary=None):
    """Read exactly the 3.0.8 contract. The installed Python client adds ExecuteDQL."""
    lib='github.com/milvus-io/milvus-proto/go-api/v3@v3.0.8'
    cache=P(subprocess.check_output(['go','env','GOMODCACHE'],text=True).strip())/lib
    pool=descriptor_pool.DescriptorPool()
    pool.AddSerializedFile(dp.DESCRIPTOR.serialized_pb)
    with (binary or EXECUTABLE).open('rb')as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as blob:
        for name in ['common','schema','msg','rg','feder','milvus']:
            s=(cache/(name+'pb')/(name+'.pb.go')).read_text()
            raw=re.search(r'var file_\w+_rawDesc = \[\]byte\{([^}]+)\}',s)[1]
            buf=bytes(int(x,16)for x in re.findall(r'0x[\da-fA-F]+',raw))
            assert blob.find(buf)>=0,name
            pool.AddSerializedFile(buf)
    rpc=pool.FindServiceByName(service).methods
    assert len(rpc)==149
    return rpc

def routes():
    folder=P(os.environ['C'])/'internal/distributed/proxy/httpserver'
    const=dict(re.findall(r'^\s*(\w+)\s*=\s*["`]{1}([^"`]+)["`]',(folder/'constant.go').read_text(),re.M))
    result=[]
    for version,prefix in [(1,'/v1'),(2,'/v2/vectordb')]:
        src=(folder/('handler_v%d.go'%version)).read_text()
        pairs=re.findall(r'^\s*router\.(\w+)\(([^,]+),',src,re.M)
        for verb,expr in pairs:
            result.append((verb,prefix+''.join(const[x.strip()]for x in expr.split('+'))))
    assert len(result)==len(set(result))
    return result

def post(uri,path,body=None,verb='POST'):
    data=json.dumps(body or {}).encode()if verb!='GET' else None
    req=urllib.request.Request(uri+path,data,{'Content-Type':'application/json','Accept':'application/json','Accept-Type-Allow-Int64':'true'},method=verb)
    try:
        try:res=urllib.request.urlopen(req,timeout=15)
        except urllib.error.HTTPError as e:res=e
        with res:
            raw=res.read()
            try:v=json.loads(raw)
            except ValueError:return dict(http=res.status,code=None),None
            return dict(http=res.status,code=v.get('code')),v.get('data',v.get('resource_group'))
    except (OSError,ValueError)as exc:return dict(transport=type(exc).__name__),None

def inputs(label):
    # Default/negative cases for endpoints needing a second topology or another object.
    c='ProbeCases'
    return {
        'HasCollection':dict(collection_name=c),'DescribeCollection':dict(collection_name=c),
        'GetCollectionStatistics':dict(collection_name=c),'LoadCollection':dict(collection_name=c,replica_number=1),
        'GetPartitionStatistics':dict(collection_name=c,partition_name='_default'),
        'HasPartition':dict(collection_name=c,partition_name='_default'),
        'ShowPartitions':dict(collection_name=c),'GetLoadState':dict(collection_name=c),
        'GetLoadingProgress':dict(collection_name=c),'GetReplicas':dict(collection_name=c),
        'GetPersistentSegmentInfo':dict(collectionName=c),'GetQuerySegmentInfo':dict(collectionName=c),
        'ListAliases':dict(collection_name=c),'DescribeIndex':dict(collection_name=c),
        'GetIndexStatistics':dict(collection_name=c),'GetIndexState':dict(collection_name=c,index_name='vector'),
        'GetIndexBuildProgress':dict(collection_name=c,index_name='vector'),
        'Query':dict(collection_name=c,expr='id >= 0',output_fields=['count(*)']),
        'Flush':dict(collection_names=[c]),'GetMetrics':dict(request='{"metric_type":"system_info"}'),
        'Connect':dict(client_info={'sdk_type':'Python','sdk_version':'3.0.7'}),
        'DescribeResourceGroup':dict(resource_group='__default_resource_group'),
        'DescribeDatabase':dict(db_name='default'),'ListIndexedSegment':dict(collection_name=c,index_name='vector'),
        'SelectUser':dict(include_role_info=True),'SelectRole':dict(include_user_info=True),
        'RunAnalyzer':dict(analyzer_params='{"tokenizer":"standard"}',placeholder=['QzIgdGVzdA==']),
        'ComputePhraseMatchSlop':dict(analyzer_params='{"tokenizer":"standard"}',query_text='milvus local',data_texts=['milvus on local']),
        'ListRowPolicies':dict(collection_name=c),'ListSnapshots':dict(collection_name=c),
        'CreatePrivilegeGroup':dict(group_name='ProbePrivileges'),'DropPrivilegeGroup':dict(group_name='ProbePrivileges'),
        'CreateRole':dict(entity={'name':'ProbeRole'}),'AlterRole':dict(role_name='ProbeRole',description='fixture'),
        'DropRole':dict(role_name='ProbeRole'),'CreateDatabase':dict(db_name='probe_db'),
        'DropDatabase':dict(db_name='probe_db'),'RegisterLink':{},'GetVersion':{},'CheckHealth':{},
        'DumpMessages':dict(pchannel='test-no-such-channel',start_timetick=1,end_timetick=2),
        'GetCompactionState':dict(compactionID=1),'GetCompactionStateWithPlans':dict(compactionID=1)
    }.get(label,{})

def call(ch,m,args):
    rq=message_factory.GetMessageClass(m.input_type)()
    if args:json_format.ParseDict(args,rq)
    reply=message_factory.GetMessageClass(m.output_type)
    method=getattr(ch,('stream' if m.client_streaming else 'unary')+'_'+('stream' if m.server_streaming else 'unary'))
    fn=method('/'+service+'/'+m.name,response_deserializer=reply.FromString)
    payload=rq.SerializeToString()
    try:
        req=iter(()) if m.client_streaming else payload
        v=fn(req,timeout=8)
        if m.server_streaming:
            stream=v
            try:v=next(stream,None)
            finally:
                stream.cancel()
            if v is None:return {'grpc':'OK','empty_stream':True}
        status=getattr(v,'status',v)
        if hasattr(status,'error_code'):
            out=dict(grpc='OK',code=status.code,legacy=status.error_code)
        else:out=dict(grpc='OK')
        if m.name in ('HasCollection','HasPartition','GetVersion','CheckHealth'):
            out['value']=getattr(v,{'CheckHealth':'isHealthy','GetVersion':'version'}.get(m.name,'value'),None)
        return out
    except grpc.RpcError as e:
        return dict(grpc=e.code().name)
def run(uri,c,record):
    c.create_collection('ProbeCases',dimension=4,metric_type='COSINE',auto_id=False,consistency_level='Strong')
    c.insert('ProbeCases',[dict(id=1,vector=[1.,2.,3.,4.])]);c.flush('ProbeCases')
    for verb,path in routes():
        status,_=post(uri,path,verb=verb)
        record(verb+' '+path,**status)
    with grpc.insecure_channel(uri[7:])as ch:
        for method in methods():
            record('RPC '+method.name,**call(ch,method,inputs(method.name)))
