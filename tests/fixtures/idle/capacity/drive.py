def run(t):
 MiB=2**20
 last=0
 for n in t.plan:
  initial=t.emit('rung',goal=n,prev=last)
  t.runclient('write',last,n,2,1100)
  t.stop();t.start()
  t.runclient('recover',last,n,6,420)
  v=t.emit('passed',goal=n,prev=last)
  assert v['swap']==v['oom']==0
  last=n
  if v['free']<45*MiB:
   t.emit('reserve',goal=n);break
 if t.mode=='hold':t.runclient('soak',0,last,180,700)
 elif t.mode=='verify':t.runclient('soak',0,last,90,500)
 else:t.runclient('audit',0,last,20,500)
 t.stop()
