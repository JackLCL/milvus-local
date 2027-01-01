"""Compile a micromamba @EXPLICIT file from verified, fixed Conda artifacts."""
import hashlib, json, sys, subprocess, os
from pathlib import Path
from urllib.parse import urlsplit
cache=Path(sys.argv[1]).absolute()
cache.mkdir(mode=0o700,parents=True,exist_ok=True)
files=[]
for entry in json.loads(Path(__file__).with_name('toolchain.json').read_text()):
    url=entry['url']
    if not url.startswith("https://conda.anaconda.org/conda-forge/"):
        raise ValueError("Unexpected channel")
    src=urlsplit(url)
    p=cache/src.path.split('/')[-2]/Path(src.path).name
    p.parent.mkdir(mode=0o700,exist_ok=True)
    if not p.exists():
        subprocess.run(['curl','-q','--fail','--location','--proto','=https','--proto-redir','=https','--retry','3','--output',str(p),url],check=True)
    if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=entry['sha256']:
        raise ValueError(p.name)
    files.append(p.as_uri())
(cache/'explicit.txt').write_text('@EXPLICIT\n'+'\n'.join(files)+'\n')
print(len(files),'compiler dependencies checked')
