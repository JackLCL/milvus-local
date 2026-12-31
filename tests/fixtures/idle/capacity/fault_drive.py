import time,shutil,os
def expose(t):
 d=t.w;assert d.parent.is_mount() and d.stat().st_dev!=t.root.stat().st_dev and shutil.disk_usage(d).total<=2**30
 pad=d/'reserve.tmp'
 log=d/'db/logs/milvus.log'
 before=log.stat().st_size if log.is_file() else 0
 try:
  with pad.open('xb') as f:
   sz=(shutil.disk_usage(d).free-2*2**20)//4096*4096
   assert 0<sz<2**30
   os.posix_fallocate(f.fileno(),0,sz)
   t.emit('limited',allocated=sz)
   for i in range(200):
    time.sleep(.1)
    txt=log.read_bytes()[before:].lower() if log.is_file() else b''
    if b'no space left' in txt:break
   t.emit('disk_error',occurrences=txt.count(b'no space left'),elapsed=(i+1)/10)
 finally:
  pad.unlink(missing_ok=True)
  t.emit('reclaimed')
def run(t):
 n=t.plan[0]
 t.emit('rung',goal=n,prev=0)
 try:
  t.runclient('write',0,n,3,220)
 except AssertionError:
  t.emit('failed_load')
  if not t.json.loads(t.cli('./milvus','status','--json'))['ready']:t.start()
 t.runclient('audit',0,n,10,280)
 t.stop()
 t.start()
 t.runclient('audit',0,n,15,280)
 t.emit('passed',goal=n)
 t.stop()
