#!/usr/bin/env python3
"""Check a complete rebuild without running it."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from compact import LOCK, validate, require
from hashlib import sha256

for name, key, size in [
    ('.cache/download/' + LOCK['kit_name'], 'compact_kit', 152577460),
    ('.cache/kit/runtime.json', 'compact_runtime', None),
    ('.cache/engine-v2/milvus', 'go_engine', None),
    ('out/milvus', 'expanded_digest', LOCK['expanded_bytes']),
    ('out/milvus.run', 'archive_digest', LOCK['archive_bytes']),
    ('out/' + LOCK['archive'], 'archive_digest', LOCK['archive_bytes']),
]:
    validate(Path(name), LOCK[key], size)
    print('PASS', name, LOCK[key])

sys.path.insert(0, str(Path('installer').resolve()))
from generate import render
url = 'https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.2'
require(sha256(render(url).encode()).hexdigest() == LOCK['install_sh'],
        'Mismatch in release-mode installer generated in memory')
print('PASS release installer in memory', LOCK['install_sh'])
