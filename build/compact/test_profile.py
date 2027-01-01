"""Local input and output failure checks. No SDK, checkout or network needed."""
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from compact import LOCK, NAMES, members, validate, verify


class ProfileChecks(unittest.TestCase):
    def test_lock(self):
        self.assertEqual(len(NAMES), 4)
        self.assertEqual(sum(item['bytes'] for item in LOCK['native'].values()), 244089312)
        self.assertEqual(sum(item['source_prefixes'] for item in LOCK['native'].values()), 5241)
        self.assertEqual(len({item['after'] for item in LOCK['native'].values()}), 4)

    def test_bad_overlay(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / 'empty.tar.gz'
            with tarfile.open(archive, 'w:gz') as stream:
                entry = tarfile.TarInfo('../../bad')
                entry.size = 1
                stream.addfile(entry, io.BytesIO(b'x'))
            with self.assertRaisesRegex(ValueError, 'Wrong size'):
                list(members(archive))

    def test_checksum_and_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'object'
            p.write_bytes(b'x')
            with self.assertRaisesRegex(ValueError, 'Wrong checksum'):
                validate(p, '0' * 64, 1)
            link = p.with_name('alias')
            link.symlink_to(p)
            with self.assertRaisesRegex(ValueError, 'regular file'):
                validate(link, '0' * 64)
            for name in NAMES:
                with self.assertRaisesRegex(ValueError, 'Object mismatch'):
                    verify(b'ELF', name)

    def test_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'keep'
            p.write_bytes(b'keep')
            result = subprocess.run([sys.executable, '-IBS', HERE / 'compact.py',
                                     'pack', tmp, p], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b'Output must be new', result.stderr)
            self.assertEqual(p.read_bytes(), b'keep')


if __name__ == '__main__':
    unittest.main()
