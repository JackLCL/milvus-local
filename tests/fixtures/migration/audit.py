"""Offline assertion checks on sanitized migration observations."""
from pathlib import Path
import sys,json
assert __debug__
def check(path):
 rows=[json.loads(x)for x in Path(path).read_text().splitlines()]
 phases=[r['phase']for r in rows]
 assert phases==['source_check','verified','backup','backup','source_stopped','target_check']+['target_ready','restored','verified','postcheck','project_removed']*2
 assert rows[0]['backup_sha256']=='272c42d4098a83fb6f77bb8d00c586ba1e9d5565a42be285229114c1b1be1677'
 assert rows[0]['source_network']=='private-lo' and rows[0]['backup_version']=='0.6.4'
 assert rows[4]['s3_offline'] and rows[4]['local_offline'] and rows[4]['inserted_after_backup']==1
 assert 'milvusdb/milvus:v3.0.8'in rows[5]['images']
 assert rows[1]['name']=='source'
 for offset,fmt,strategy in [(0,'snapshot','restore_snap'),(1,'binlog','merged_seg')]:
  a=rows[2+offset];d,r,v,p,c=rows[6+5*offset:11+5*offset]
  assert a['format']==r['format']==d['mode']==v['name']==p['mode']==c['mode']==fmt
  assert a['verified_hashes'] and not a['archived_source_credentials'] and a['pause_gc'] and a['bytes']>0 and a['objects']>0
  assert d['empty'] and d['fresh'] and d['loopback'] and d['host_binds']==0 and d['mq']=='rocksmq' and d['cpus']==2 and d['mem_bytes']==4294967296
  assert r['strategy']==strategy and r['rebuild_index']==a['l0compact']==(fmt=='binlog')
  assert dict(v,name='source')==rows[1]
  assert v['version']=='3.0.8'and v['field_types_and_values'] and v['auto_id_exact'] and v['manual_pks']==[1,2,7]
  assert v['hnsw_rows']==4590 and v['hnsw_f32_exact'] and v['partitions']==3 and v['upserts']==36 and v['deletes']==18
  assert v['flat_top1']==v['hnsw_filtered_top1']==3 and v['after_backup_row_absent'] and p['auto_id_new_unique'] and p['hashes_still_valid']
  assert c['volumes']==c['networks']==c['containers']==0
  print('PASS',fmt,strategy,a['objects'],'archive files;',v['hnsw_rows'],'HNSW rows plus FLAT and AutoID')
 print('source sha256',rows[0]['sha256'])
if __name__=='__main__':check(sys.argv[1]if len(sys.argv)>1 else 'locked.jsonl')
