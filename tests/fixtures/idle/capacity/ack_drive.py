import json,time,os,shutil
outcome=None
def hold(t):
 d=t.w;assert d.parent.is_mount()and d.stat().st_dev!=t.root.stat().st_dev and shutil.disk_usage(d).total<=2**30
 with (d/'pressure.tmp').open('xb')as f:
  sz=(shutil.disk_usage(d).free-128*1024)//4096*4096
  assert 0<sz<2**30
  os.posix_fallocate(f.fileno(),0,sz)
  t.emit('pressure',allocated=sz)
def run(t):
 n=14000
 t.emit('rung',goal=n,prev=0)
 t.runclient('write',0,10000,2,210)
 pid=int(json.loads(t.cli('./milvus','status','--json'))['pid'])
 assert pid>1 and 'memfd' in t.cli('readlink',f'/proc/{pid}/exe'), 'unexpected server identity'
 try:
  t.runclient('fault',10000,n,0,65)
  state=[json.loads(x)for x in (t.loc/'events.jsonl').read_text().splitlines()]
  result=next(a['ack']for a in state if a['phase']=='outcome')
  assert t.w.parent.is_mount() and t.w.parent.parent.parent==t.root/'temp'
  t.cli('sh','-c','if [ -e /proc/$1/exe ]; then kill -KILL "$1"; echo sent; else echo exited; fi','sh',str(pid))
  time.sleep(.4)
  log=(t.w/'db/logs/milvus.log').read_bytes().lower()
  t.emit('interrupted',ack=result,no_space_occurrences=log.count(b'no space left'))
 finally:
  (t.w/'pressure.tmp').unlink(missing_ok=True)
  t.emit('pressure_off')
 t.start()
 t.runclient('postcheck',10000,n,0,200)
 t.stop()
