def run(t):
 n=t.plan[0]
 t.emit('rung',goal=n,prev=0)
 t.runclient('write',0,n,3,650)
 t.stop();t.start()
 t.runclient('soak',0,n,120,640)
 t.emit('passed',goal=n,prev=0)
 t.stop()
 t.start()
 t.runclient('audit',0,n,12,380)
 t.stop()
