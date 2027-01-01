#!/usr/bin/env python3
"""Compose the frozen Linux amd64 native profile. No network or binary execution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
LOCK = json.loads((HERE / 'lock.json').read_text())
NAMES = sorted(LOCK['native'])
ASSET = LOCK['kit_name']


def require(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def validate(path, digest, size=None):
    require(path.is_file() and not path.is_symlink(), 'Need a regular file: ' + path.name)
    require(size is None or path.stat().st_size == size, 'Wrong size: ' + path.name)
    require(sha(path) == digest, 'Wrong checksum: ' + path.name)


def verify(data, name):
    item = LOCK['native'][name]
    require(len(data) == item['bytes'] and hashlib.sha256(data).hexdigest() == item['after'],
            'Object mismatch: ' + name)
    require(data[:6] == b'\x7fELF\x02\x01' and data[16:20] == b'\x03\x00>\x00',
            'Not an amd64 DSO: ' + name)
    print('PASS', name, len(data), item['after'])


def members(path):
    validate(path, LOCK['overlay_digest'], LOCK['overlay_bytes'])
    with tarfile.open(path, 'r|gz') as stream:
        names = []
        for entry in stream:
            name = entry.name
            require(name in NAMES and name not in names and entry.isfile()
                    and entry.mode == 0o644 and not entry.uid and not entry.gid
                    and not entry.mtime and not entry.pax_headers
                    and entry.size == LOCK['native'][name]['bytes'],
                    'Unexpected archive member or metadata')
            names.append(name)
            buf = stream.extractfile(entry).read()
            verify(buf, name)
            yield name, buf
            del buf
        require(names == NAMES, 'Wrong member set or order')


def compress(root, output, files, mode):
    with output.open('xb') as out:
        flags = ['tar', '--format=gnu', '--sort=name', '--owner=0', '--group=0',
                 '--numeric-owner', '--mtime=@0', '--mode=' + mode, '-C', root, '-cf', '-']
        with subprocess.Popen(flags + files, stdout=subprocess.PIPE) as tar:
            try:
                subprocess.run(['gzip', '-n', '-1'], stdin=tar.stdout, stdout=out, check=True)
            finally:
                tar.stdout.close()
            require(tar.wait() == 0, 'GNU tar failed')


def pack(objects, out):
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        base = Path(tmp)
        scratch = base / 'input'
        scratch.mkdir()
        for name in NAMES:
            src = objects / name
            item = LOCK['native'][name]
            validate(src, item['after'], item['bytes'])
            shutil.copyfile(src, scratch / name)
        archive = base / LOCK['overlay']
        compress(scratch, archive, NAMES, '0644')
        for _ in members(archive):
            pass
        os.link(archive, out)
    print('PASS overlay', LOCK['overlay_digest'])


def kit(stock, overlay, out):
    archive = stock / ASSET
    validate(archive, LOCK['stock_kit'])
    resources = {LOCK['core'] + '.tar.gz': LOCK['upstream_source'], 'musl-dev.deb': LOCK['musl_dev']}
    for name, expected in resources.items():
        validate(stock / name, expected)
    validate(Path('build/native_paths.py'), LOCK['native_paths'])
    sys.path.insert(0, str(Path('build').resolve()))
    from native_paths import validate_meta, PRIVATE
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        base = Path(tmp)
        subprocess.run(['tar', '-xzf', archive, '--no-same-owner', '-C', base], check=True)
        root = base / 'kit'
        validate(root / 'runtime.json', LOCK['stock_runtime'])
        runtime = validate_meta(root)
        files = root / 'files'
        keys = [k for k in runtime['order'] if k != '@engine']
        require(len(keys) == len(set(keys)) == 89, 'Unexpected native member count')
        for k in keys:
            validate(files / k, k)
        for name, data in members(overlay):
            require(not PRIVATE.search(data), 'Workstation path in native input')
            alias = '/@milvus/lib/' + name
            old = runtime['files'][alias]
            new = LOCK['native'][name]['after']
            require(list(runtime['files'].values()).count(old) == 1, 'Unexpected alias')
            with (files / new).open('xb') as f:
                f.write(data)
            (files / old).unlink()
            runtime['files'][alias] = new
            runtime['order'][runtime['order'].index(old)] = new
            del data
        (root / 'runtime.json').write_text(json.dumps(runtime, indent=2) + '\n')
        validate(root / 'runtime.json', LOCK['compact_runtime'])
        validate_meta(root)
        ready = base / 'download'
        ready.mkdir()
        compress(base, ready / ASSET, ['kit'], 'u+rwX,go+rX,go-w')
        validate(ready / ASSET, LOCK['compact_kit'])
        for name, digest in resources.items():
            shutil.copyfile(stock / name, ready / name)
            validate(ready / name, digest)
        out.mkdir()
        for item in ready.iterdir():
            item.rename(out / item.name)
    print('PASS 85 unchanged + 4 replaced, compact kit', LOCK['compact_kit'])


def main():
    os.umask(0o077)
    for key in ('GZIP', 'TAR_OPTIONS', 'GZIP_OPT'):
        os.environ.pop(key, None)
    os.environ.update(LC_ALL='C', TZ='UTC')
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='cmd', required=True)
    commands.add_parser('verify').add_argument('overlay', type=Path)
    p = commands.add_parser('pack')
    p.add_argument('objects', type=Path)
    p.add_argument('out', type=Path)
    p = commands.add_parser('kit')
    p.add_argument('stock', type=Path)
    p.add_argument('overlay', type=Path)
    p.add_argument('out', type=Path)
    a = parser.parse_args()
    if a.cmd == 'verify':
        for _ in members(a.overlay):
            pass
        print('PASS overlay', LOCK['overlay_digest'])
        return
    require(not a.out.exists() and not a.out.is_symlink(), 'Output must be new')
    if a.cmd == 'pack':
        pack(a.objects, a.out)
    else:
        kit(a.stock, a.overlay, a.out)


if __name__ == '__main__':
    main()
