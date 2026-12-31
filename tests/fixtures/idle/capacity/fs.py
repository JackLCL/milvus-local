import subprocess as sp,os,tempfile,shutil,contextlib
from pathlib import Path as P
root=P(__file__).resolve().parent
def sudo(*a):sp.run(['sudo','-n',*a],check=True,timeout=60)

def limit_service(docker, cid, read, emit):
    # Keep the verified 512 MiB admission budget and its raw high-water mark.
    # Reserve 2 MiB before copying, installing or starting the service because
    # cgroup v1 can report a transient charge above its configured limit.
    docker('update', '--memory', '510m', '--memory-swap', '510m', cid)
    memory = int(read('limit_in_bytes'))
    memsw = int(read('memsw.limit_in_bytes'))
    assert memory == memsw == 510 * 2**20
    emit('service_limit', memory_bytes=memory, memsw_bytes=memsw)


@contextlib.contextmanager
def space():
 tmp=P(tempfile.mkdtemp(dir=root/'temp'))
 img=tmp/'local.img';mnt=tmp/'mnt'
 mnt.mkdir()
 try:
  with img.open('xb')as f:f.truncate(1<<30)
  assert img.is_file() and img.stat().st_size==1<<30
  sp.run(['mkfs.ext4','-q','-b','4096','-m','0','-E','lazy_itable_init=0,lazy_journal_init=0',img],check=True)
  sudo('mount','-t','ext4','-o','loop,nosuid,nodev,noatime',img,mnt)
  assert mnt.is_mount()
  work=mnt/'work'
  sudo('mkdir','-m','700',work)
  sudo('chown',str(os.getuid())+':'+str(os.getgid()),work)
  assert (1<<29)<shutil.disk_usage(work).free<=(1<<30)
  yield work
 finally:
  if mnt.is_mount():sudo('umount',mnt)
  if not mnt.is_mount():
   img.unlink(missing_ok=True);mnt.rmdir();tmp.rmdir()
if __name__=='__main__':
 with space()as w: print(shutil.disk_usage(w))
