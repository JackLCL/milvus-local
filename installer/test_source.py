"""Check source bootstrap control flow offline. See test.py for real package tests."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "install.sh"


class SourceInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tools = self.root / "bin"
        self.build = self.root / "build"
        self.tools.mkdir()
        self.build.mkdir()
        self.env = dict(HOME=tmp.name, PATH=f"{self.tools}:/usr/bin:/bin", TMPDIR=str(self.build))
        self.tool("uname", "echo Linux x86_64")
        for name in ("curl", "gcc", "g++", "go", "uv", "patch", "pkg-config", "sha256sum"):
            self.tool(name, "exit 99")
        self.tool("python3", "exit 0")
        self.tool("docker", 'test "$1" = info')
        self.tool("git", 'echo "$*" >> "$HOME/git.log"')
        self.tool("make", """test "$1" = --no-print-directory
test "$2" = -C
test -d "$3"
test "$4" = install
echo '{"ready":true}'""")

    def tool(self, name, body):
        path = self.tools / name
        path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
        path.chmod(0o700)

    def pipe(self, *args):
        result = subprocess.run(
            ["bash", "-s", "--", *args], input=SCRIPT.read_text(), text=True,
            cwd=self.root, env=self.env, capture_output=True, timeout=10,
        )
        self.assertEqual(list(self.build.iterdir()), [])
        return result

    def test_install(self):
        result = self.pipe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '{"ready":true}\n')
        commands = (self.root / "git.log").read_text().splitlines()
        revision = commands[-1].split()[-1]
        self.assertEqual(revision, "4298071bebd5e843fcd9234f74519804c523599e")
        self.assertIn("fetch ", commands[-2])
        self.assertIn(revision, commands[-2])

    def test_help_links_to_binary_without_building(self):
        result = self.pipe("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("source build", result.stderr)
        self.assertIn("#install-and-start", result.stderr)
        self.assertFalse((self.root / "git.log").exists())

    def test_unsupported_python(self):
        self.tool("python3", "exit 1")
        result = self.pipe()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Python", result.stderr)
        self.assertFalse((self.root / "git.log").exists())

    def test_failure_propagates(self):
        self.tool("make", "exit 7")
        self.assertEqual(self.pipe("--json").returncode, 7)

    def test_no_fetch_on_bad_input_or_missing_docker(self):
        self.assertEqual(self.pipe("--unknown").returncode, 2)
        self.tool("docker", "exit 1")
        result = self.pipe()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Docker", result.stderr)
        self.assertFalse((self.root / "git.log").exists())


if __name__ == "__main__":
    unittest.main()
