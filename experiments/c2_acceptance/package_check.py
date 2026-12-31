"""Verify the tested artifact, CLI, repository boundary and packaged protocol."""
import json,hashlib,os,socket,subprocess as sp,tempfile,time,shutil,stat
from pathlib import Path as P
from pair import L,save
from stage_assets import inputs, sources
from surface import methods
def cmd(*args,**kw):return sp.check_output(args,text=True,**kw).strip()
def sha(p):
    with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def main(out):
    assert __debug__ and os.getpid()==1 and [i[1] for i in socket.if_nameindex()]==['lo']
    package=P(os.environ['C2_RUN'])
    assert sha(package)==os.environ['C2_PACKAGE']
    identity=inputs()
    release=json.loads(package.with_name('release.json').read_text())
    manifest=json.loads(package.with_name('manifest.json').read_text())
    asset=package.with_name(release['asset'])
    assert not asset.is_symlink() and sha(asset)==identity['release']
    r=dict(release=identity['release'], engine=identity['engine'], core=identity['core'],
           package_bytes=identity['bytes'], source_files=sources())
    pin=json.loads(P(__file__).with_name('contract.json').read_text())['pin']
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        other=P(tmp)/'milvus'
        container=cmd('docker','create','--network=none',pin['image'])
        try:
            sp.run(['docker','cp',container+':/milvus/bin/milvus',other],check=True,timeout=60)
        finally:
            sp.run(['docker','rm','-v',container],check=True,timeout=20)
        r['stock']=sha(other)
        assert r['stock']==pin['stock']
        rpc=[m.name for m in methods()]
        assert [m.name for m in methods(other)]==rpc
        r['public_rpc_count']=len(rpc)
    with tempfile.TemporaryDirectory(dir=out) as folder:
        p=P(folder);exe=p/'milvus';corrupt=p/'bad.run'
        env=dict(PATH='/bin:/usr/bin',HOME=str(p),TMPDIR=str(p))
        def run(*args,check=True):return sp.run(args,env=env,cwd=p,text=True,capture_output=True,check=check,timeout=150)
        def status():return json.loads(run(exe,'status','--json',check=False).stdout)
        def procs():return [int(f.name) for f in P('/proc').glob('[0-9]*') if (f/'exe').exists()]
        shutil.copyfile(package,corrupt);corrupt.chmod(0o700)
        with corrupt.open('r+b')as f:f.truncate(corrupt.stat().st_size-41)
        assert run(corrupt,exe,check=False).returncode!=0 and not exe.exists()
        r['reject_truncation']=True
        corrupt.unlink()
        t=time.monotonic();run(package,exe)
        r['extract_s']=round(time.monotonic()-t,3)
        assert list(p.iterdir())==[exe] and stat.S_IMODE(exe.stat().st_mode)==0o700
        info=json.loads(run(exe,'version','--json').stdout)
        for key in ('local_version', 'version', 'platform'):
            assert info[key]==manifest[key]==release[key]
            r[key]=info[key]
        assert info['local_version']==info['version']+'-local.2'
        assert info['platform']=='linux/amd64'
        assert asset.name==f"milvus-local-v{info['local_version']}-linux-amd64.run"
        assert run(exe,'--version').stdout.split()==[
            'Milvus','Local','v'+info['local_version'],'Milvus','Core','v'+info['version'],'Platform',info['platform']]
        r['installed_bytes']=exe.stat().st_size
        r['single_file']=True
        initial=exe.stat()
        r['same_version_exit']=run(package,exe,check=False).returncode
        assert sha(exe)==r['engine'] and initial.st_ino==exe.stat().st_ino and initial.st_mtime_ns==exe.stat().st_mtime_ns
        r['no_overwrite']=True
        t=time.monotonic();run(exe)
        try:
            s=status();pid=s['pid']
            r['start_s']=round(time.monotonic()-t,3)
            assert s['ready'] and s['uri']=='http://127.0.0.1:19530' and s['version']=='3.0.8'
            assert s['local_version']==info['local_version']
            assert set(procs())=={1,pid} and str(exe)in P(f'/proc/{pid}/maps').read_text()
            r['live_install_exit']=run(package,exe,check=False).returncode
            assert initial.st_ino==exe.stat().st_ino and initial.st_mtime_ns==exe.stat().st_mtime_ns
            run(exe)
            assert status()['pid']==pid and set(procs())=={1,pid}
            r.update(repeat_start=True,service_processes=1,json_status=True)
        finally:run(exe,'stop')
        assert not status()['ready'] and procs()==[1]
        r['stop']=True
        r['stop_twice_exit']=run(exe,'stop',check=False).returncode
        err=run(exe,'invalid-subcommand','--json',check=False)
        r['bad_command_nonzero']=err.returncode!=0
        try:r['error_json']=isinstance(json.loads(err.stdout or err.stderr),dict)
        except ValueError:r['error_json']=False
    save(out/'package.json',r)
if __name__=='__main__':
    import sys
    main(P(sys.argv[1]).resolve())
