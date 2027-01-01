"""Link in the isolated tree. Preserve the pinned ELF layout without host paths."""
import shlex
import json
import re
import subprocess as sp
import sys
from pathlib import Path
kind, variant = sys.argv[1:]
if kind not in ('core', 'storage') or variant not in ('orig', 'changed'):
    raise ValueError('Unknown variant')
output = Path('/work') / (kind+'.so')
args = json.loads((Path('/inputs') / (kind+'.json')).read_text())
if variant == 'changed':
    args = [s.replace('/inputs/orig/', '/inputs/changed/') for s in args]
if kind == 'storage':
    # GNU gold uses the string size at link time to place later sections. The
    # original build reserved 6584 bytes, including the GCC-supplied path.
    # Replace the temporary component with zeros just as CMake RPATH_CHANGE
    # does at install time. Never use these paths when running the program.
    anchor = '-Wl,-rpath,$ORIGIN'
    if args.count(anchor) != 1:
        raise ValueError('Expected one storage rpath')
    marker = '$ORIGIN:/reserved/'
    # Discover any runtime directory injected by the user's compiler specs.
    trial = sp.run([args[0], '-###', '-shared', '-o', '/work/probe.so', '-x', 'c++', '/dev/null'],
                   text=True, capture_output=True, check=True)
    line, = [s for s in trial.stderr.splitlines() if '/collect2 ' in s]
    words = shlex.split(line)
    paths = [words[i+1] for i,w in enumerate(words) if w == '-rpath']
    if not all(p.startswith('/') and p.endswith('/lib') and ':' not in p for p in paths):
        raise ValueError('unexpected injected compiler rpath')
    fill = marker.ljust(6584-sum(len(p.encode())+1 for p in paths), 'x')
    args[args.index(anchor)] = '-Wl,-rpath,' + fill
sp.run(args, check=True)
sp.run(['strip','--strip-unneeded',output],check=True)
if kind == 'storage':
    def paths():
        d = sp.check_output(['readelf','-d',output])
        return re.findall(rb'\((?:RUNPATH|RPATH)\).*?\[([^\]]+)\]', d)
    old, = paths()
    if len(old)!=6584 or fill.encode() not in old:
        raise ValueError((len(old),old[:26],old[-27:]))
    raw = output.read_bytes()
    if raw.count(b'\0'+old+b'\0') != 1:
        raise ValueError('Ambiguous storage runpath')
    output.write_bytes(raw.replace(old,b'$ORIGIN'.ljust(len(old),b'\0')))
    if paths()!=[b'$ORIGIN']:
        raise ValueError('Relocation failed')
