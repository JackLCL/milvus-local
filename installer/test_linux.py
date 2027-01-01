"""Exercise the Linux quickstart against the real release installers without a network."""

import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPT = (ROOT / "install-linux.sh").read_text()
VERSION = "3.0.8-local.2"
BASE = f"https://github.com/JackLCL/milvus-local/releases/download/v{VERSION}"


def x86_installer(lock):
    # Recreate the signed installer without requiring a local Milvus build.
    body = (HERE / "install.sh.in").read_text()
    fields = dict(local_version=VERSION, base_url=BASE, asset=lock["archive"],
                  bytes=lock["archive_bytes"], sha256=lock["archive_digest"],
                  raw=lock["expanded_bytes"], engine=lock["expanded_digest"])
    for key, value in fields.items():
        body = body.replace(f"@{key}@", str(value))
    return body.encode()


class LinuxInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="milvus install ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.stage = self.home / "tmp"
        self.stage.mkdir()
        self.log = self.home / "requests"
        self.env = dict(HOME=tmp.name, PATH=f"{tmp.name}:/usr/bin:/bin",
                        TMPDIR=str(self.stage), OS="Linux", ARCH="x86_64")
        self.tool("uname", 'case "$1" in -s) echo "$OS";; -m) echo "$ARCH";; esac')
        self.tool("getconf", "echo 4096")
        self.tool("curl", """
while [[ $1 != --output ]]; do shift; done
url=${!#}
echo "$url" >> "$HOME/requests"
case "$url" in
    */install*.sh) cp "$HOME/${url##*/}" "$2" ;;
    *.run) echo 'invalid package' > "$2" ;;
    *) exit 1 ;;
esac
""")
        lock = json.loads((ROOT / "build/compact/lock.json").read_text())
        arm = json.loads((ROOT / "release/arm64.json").read_text())["assets"]
        for name, content, expected in [
            ("install.sh", x86_installer(lock), lock["install_sh"]),
            ("install-arm64.sh", (HERE / "install-arm64.sh").read_bytes(), arm["install-arm64.sh"]),
        ]:
            self.assertEqual(hashlib.sha256(content).hexdigest(), expected)
            (self.home / name).write_bytes(content)

    def tool(self, name, body):
        path = self.home / name
        path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
        path.chmod(0o700)

    def reject(self, code, *args):
        result = subprocess.run(["bash", "-s", "--", "--json", *args], input=SCRIPT,
                                env=self.env, cwd=self.home, text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["code"], code, result.stderr)
        self.assertEqual(list(self.stage.iterdir()), [])
        self.assertFalse((self.home / ".local/bin/milvus").exists())

    def quickstart(self, *args):
        # Exercise a successful installation without the full release binary.
        installer = self.home / "install.sh"
        pin = hashlib.sha256(installer.read_bytes()).hexdigest()
        installer.write_text("""set -eu
mkdir -p "$HOME/.local/bin"
echo '#!/bin/bash' > "$HOME/.local/bin/milvus"
echo 'exit 0' >> "$HOME/.local/bin/milvus"
chmod 700 "$HOME/.local/bin/milvus"
if [[ ${!#} == --json ]]; then echo '{"ready":true}'; fi
""")
        script = SCRIPT.replace(pin, hashlib.sha256(installer.read_bytes()).hexdigest())
        return subprocess.run(["bash", "-s", "--", *args], input=script,
                              env=self.env, cwd=self.home, text=True, check=True,
                              capture_output=True, timeout=10)

    def test_milvus_on_path(self):
        self.env["PATH"] += f":{self.home}/.local/bin"
        result = self.quickstart()
        self.assertIn("just run 'milvus'", result.stderr)
        self.assertNotIn("export PATH", result.stderr)
        subprocess.run(["milvus"], env=self.env, check=True)

    def test_path_hint_works_in_the_calling_shell(self):
        profile = self.home / ".bashrc"
        profile.write_text("# existing config\n")
        result = self.quickstart()
        self.assertEqual(profile.read_text(), "# existing config\n")
        self.assertFalse((self.home / ".profile").exists())
        hint = result.stderr.splitlines()[-1].strip()
        self.assertEqual(hint, 'export PATH="$PATH:$HOME/.local/bin"')
        subprocess.run(["bash", "-ec", hint + '\nmilvus'], env=self.env, check=True)

    def test_existing_milvus_takes_precedence(self):
        self.tool("milvus", 'touch "$HOME/executed"')
        self.env["PATH"] += f":{self.home}/.local/bin"
        result = self.quickstart()
        self.assertFalse((self.home / "executed").exists())
        self.assertIn("Another command", result.stderr)
        self.assertIn("~/.local/bin/milvus", result.stderr)
        self.assertNotIn("export PATH", result.stderr)

    def test_json_has_no_command_hint(self):
        result = self.quickstart("--json")
        self.assertEqual(result.stdout, '{"ready":true}\n')
        self.assertEqual(result.stderr, "")

    def test_failed_install_has_no_command_hint(self):
        result = subprocess.run(["bash"], input=SCRIPT, env=self.env, cwd=self.home,
                                text=True, capture_output=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("[checksum]", result.stderr)
        self.assertNotIn("export PATH", result.stderr)

    def test_routes_only_the_matching_installer_and_package(self):
        for machine, arch, installer in [
            ("x86_64", "amd64", "install.sh"),
            ("aarch64", "arm64", "install-arm64.sh"),
            ("arm64", "arm64", "install-arm64.sh"),
        ]:
            with self.subTest(machine=machine):
                self.env["ARCH"] = machine
                self.log.write_text("")
                self.reject("checksum")  # Only the package is corrupt.
                self.assertEqual(self.log.read_text().splitlines(), [
                    f"{BASE}/{installer}", f"{BASE}/milvus-local-v{VERSION}-linux-{arch}.run",
                ])

    def test_unsupported_hosts_make_no_requests(self):
        for system, machine in [("Darwin", "arm64"), ("Linux", "armv7l"), ("Linux", "riscv64")]:
            self.env.update(OS=system, ARCH=machine)
            self.reject("platform")
        self.assertFalse(self.log.exists())

    def test_changed_installer_cannot_run(self):
        (self.home / "install.sh").write_text("touch \"$HOME/executed\"\n")
        self.reject("checksum")
        self.assertFalse((self.home / "executed").exists())

    def test_download_failure(self):
        self.tool("curl", "exit 22")
        self.reject("download")

    def test_explicit_package_source(self):
        self.reject("source", "--source", str(self.home))
        self.assertEqual(self.log.read_text().splitlines(), [f"{BASE}/install.sh"])


if __name__ == "__main__":
    unittest.main()
