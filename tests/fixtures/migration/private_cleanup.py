"""Remove only this test's private temp tree, once no owned project is active."""
from pathlib import Path
import os,re,sys,shutil
here=Path(__file__).resolve().parent
p=Path(sys.argv[1])
if not (p.parent==here and p.resolve()==p and p.is_dir() and not p.is_symlink() and re.fullmatch(r'run-[a-zA-Z0-9]{8}',p.name)):
 raise ValueError("expected private migration run directory")
if p.stat().st_uid!=os.getuid() or p.stat().st_mode&0o077 or (p/'active-project').exists() or not (p/'private.log').is_file():
 raise ValueError("directory not owned by test or project still active")
shutil.rmtree(p)
