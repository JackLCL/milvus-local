import os,sys
from pathlib import Path as P
sys.path.insert(0,str(P(__file__).resolve().parents[3]/'tests'))
import lingua
def check(c,write,home):
 for kind in ['lingua',{'type':'lingua'}]:
  lingua.analyze(c,lingua.LINGUA,analyzer_params=lingua.params(kind))
 lingua.analyze(c,lingua.WHATLANG,analyzer_params=lingua.params())
 if write:
  lingua.create(c)
  data=[dict(id=i,text=text)for i,text in enumerate(lingua.TEXTS)]
  assert c.insert(lingua.NAME,data)['insert_count']==len(data)
  c.flush(lingua.NAME,timeout=120)
 lingua.verify(c)
 models=list((home/'models').glob('*.bin'))
 if os.environ.get('OFFLINE')=='1':assert len(models)==0
 else:assert len(models)==1
 return len(models)
