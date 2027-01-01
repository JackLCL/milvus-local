"""Offline policy, action and strict-installer checks. No credentials, keys or releases."""

from pathlib import Path
import hashlib
import json
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REPO = "JackLCL/milvus-local"
TAG = "v3.0.8-local.3"
ASSET = f"milvus-local-{TAG}-linux-amd64.run"
REF = f"refs/tags/{TAG}"
WORKFLOW = f"{REPO}/.github/workflows/release.yml@{REF}"
SAN = f"https://github.com/{WORKFLOW}"
PREDICATE = f"https://github.com/{REPO}/releases/attestation/v1"
COMMIT = "1234abcd" * 5


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest(dist, name, items):
    file = dist / name
    file.write_text("".join(f"{digest(dist / n)}  {n}\n" for n in items))
    return digest(file)


def mock_statement(dist, commit):
    subjects = [
        dict(name=f.name, digest=dict(sha256=digest(f)))
        for f in dist.iterdir()
        if f.name != "bundle.jsonl"
    ]
    cert = dict(
        sourceRepositoryIdentifier="1519140513",
        sourceRepositoryOwnerIdentifier="53512883",
        sourceRepositoryVisibilityAtSigning="public",
        runnerEnvironment="github-hosted",
        buildTrigger="push",
        buildSignerDigest=commit,
        sourceRepositoryDigest=commit,
        sourceRepositoryRef=REF,
        subjectAlternativeName=SAN,
        buildConfigURI=SAN,
        buildSignerURI=SAN,
        sourceRepositoryURI=f"https://github.com/{REPO}",
    )
    predicate = dict(
        kind="verified-release",
        build="external-build",
        manifest="SHA256SUMS.all",
        manifestSha256=digest(dist / "SHA256SUMS.all"),
        tag=TAG,
        releaseCommit=commit,
    )
    return [
        dict(
            verificationResult=dict(
                signature=dict(certificate=cert),
                verifiedTimestamps=[{"type": "Tlog"}],
                statement=dict(predicateType=PREDICATE, predicate=predicate, subject=subjects),
            )
        )
    ]


def mocks(bin_dir, dist, commit=COMMIT):
    bin_dir.mkdir()
    # Test only the policy layered on top of gh. This cannot sign or validate a bundle.
    cli = bin_dir / "gh"
    cli.write_text(f"""#!/usr/bin/env bash
set -eu
[[ $1 == attestation && $2 == verify && $3 == */SHA256SUMS.all ]]
shift 3
[[ $1 == --hostname && $2 == github.com && $3 == --repo && $4 == {REPO} ]]
[[ $5 == --bundle && $6 == */bundle.jsonl && $7 == --cert-identity && $8 == {SAN} ]]
bundle=$6
shift 8
[[ $1 == --cert-oidc-issuer && $2 == https://token.actions.githubusercontent.com ]]
[[ $3 == --source-ref && $4 == {REF} && $5 == --source-digest && $6 == {commit} ]]
[[ $7 == --signer-digest && $8 == {commit} && $9 == --deny-self-hosted-runners ]]
shift 9
[[ $1 == --predicate-type && $2 == {PREDICATE} ]]
shift 2
if [[ $1 == --custom-trusted-root ]]; then shift 2; fi
[[ $# == 4 && $1 == --format && $2 == json && $3 == --jq ]]
exec jq -er "$4" "$bundle"
""")
    curl = bin_dir / "curl"
    curl.write_text(f"""#!/usr/bin/env bash
set -eu
[[ " $* " == *" --proto =https --proto-redir =https "* ]]
while [[ $1 != --output ]]; do shift; done
name=$(basename -- "$2")
[[ $3 == -- && $4 == https://github.com/{REPO}/releases/download/{TAG}/"$name" ]]
exec cp -- "{dist}/$name" "$2"
""")
    cli.chmod(0o700)
    curl.chmod(0o700)


class OfflineTest(unittest.TestCase):
    def setUp(self):
        ctx = tempfile.TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.root = Path(ctx.name)
        self.dist = d = self.root / "staged assets"
        d.mkdir()
        (d / "install.sh").write_text(
            "[[ $1 == --source && $3 == --json ]] || exit 2\necho ran-installer\n"
        )
        (d / ASSET).write_text("fixture")
        (d / "NOTICE.txt").write_text("notice")
        manifest(d, "SHA256SUMS", ["install.sh", ASSET])
        self.pin = self.rehash()
        self.bundle = d / "bundle.jsonl"
        fakebin = self.root / "bin"
        mocks(fakebin, d)
        self.env = dict(PATH=f"{fakebin}:/usr/bin:/bin", HOME=ctx.name, TMPDIR=ctx.name)

    def rehash(self):
        return manifest(
            self.dist, "SHA256SUMS.all", ["install.sh", ASSET, "SHA256SUMS", "NOTICE.txt"]
        )

    def call(self, script, *args, ok=True, **env):
        p = subprocess.run(
            ["bash", HERE / script, *args],
            cwd=self.root,
            text=True,
            env={**self.env, **env},
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(p.returncode == 0, ok, p.stderr)
        return p.stdout

    def verify(self, ok=False, **env):
        self.call("verify-release.sh", self.dist, COMMIT, self.pin, ok=ok, **env)

    def test_manifest(self):
        self.call("preflight.sh", self.dist, self.pin)
        self.call("preflight.sh", self.dist, "0" * 64, ok=False)
        f = self.dist / "SHA256SUMS.all"
        valid = f.read_bytes()
        for bad in [
            valid[:-1],
            valid + valid,
            valid + b"\0",
            valid.replace(b"  ", b" "),
            valid.replace(b"NOTICE.txt", b"../file"),
            valid.replace(b"NOTICE.txt", b"-option"),
            valid.replace(b"NOTICE.txt", b"bundle.jsonl"),
            valid.replace(b"NOTICE.txt", b"a$(id)"),
        ]:
            with self.subTest(bad=bad[-25:]):
                f.write_bytes(bad)
                self.call("preflight.sh", self.dist, digest(f), ok=False)
        f.write_bytes(valid)
        for unexpected in [".hidden", "unknown", "bundle.jsonl"]:
            path = self.dist / unexpected
            path.write_text("extra")
            self.call("preflight.sh", self.dist, self.pin, ok=False)
            path.unlink()
        (self.dist / "SHA256SUMS").write_text("inconsistent")
        self.call("preflight.sh", self.dist, self.rehash(), ok=False)

    def test_unsigned_missing_or_modified_file(self):
        self.verify()
        self.bundle.write_text(json.dumps(mock_statement(self.dist, COMMIT)))
        self.verify(ok=True)
        target = self.dist / "NOTICE.txt"
        outside = self.root / "elsewhere"
        target.rename(outside)
        self.verify()
        self.call("verify-release.sh", "--runtime-only", self.dist, COMMIT, self.pin)
        target.symlink_to(outside)
        self.verify()
        target.unlink()
        outside.rename(target)
        self.verify(MILVUS_TRUSTED_ROOT=str(target))
        target.write_text("changed")
        self.verify()

    def test_arm64_verified_install(self):
        uname = self.root / "bin" / "uname"
        arm = ASSET.replace("amd64", "arm64")
        (self.dist / arm).write_text("arm fixture")
        (self.dist / "install-arm64.sh").write_text(
            '[[ $1 == --source && $3 == --json && -f "$2/' + arm + '" ]] || exit 2\n'
            'echo arm-installer\n'
        )
        manifest(self.dist, "SHA256SUMS.all",
                 ["install.sh", ASSET, "install-arm64.sh", arm, "SHA256SUMS", "NOTICE.txt"])
        self.bundle.write_text(json.dumps(mock_statement(self.dist, COMMIT)))
        (self.dist / ASSET).unlink()
        for arch in ("aarch64", "arm64"):
            with self.subTest(arch=arch):
                uname.write_text(f"#!/bin/sh\necho Linux {arch}\n")
                uname.chmod(0o700)
                self.assertEqual(self.call("install-strict.sh", COMMIT, "--json").strip(), "arm-installer")
        (self.dist / arm).write_text("modified")
        self.call("install-strict.sh", COMMIT, "--json", ok=False)

    def test_certificate(self):
        data = mock_statement(self.dist, COMMIT)
        result = data[0]["verificationResult"]
        cert = result["signature"]["certificate"]
        for field in cert:
            with self.subTest(field=field):
                previous = cert[field]
                cert[field] = "wrong"
                self.bundle.write_text(json.dumps(data))
                self.verify()
                cert[field] = previous
        result["verifiedTimestamps"] = []
        self.bundle.write_text(json.dumps(data))
        self.verify()

    def test_statement(self):
        data = mock_statement(self.dist, COMMIT)
        st = data[0]["verificationResult"]["statement"]
        for field in st["predicate"]:
            with self.subTest(field=field):
                previous = st["predicate"][field]
                st["predicate"][field] = "other"
                self.bundle.write_text(json.dumps(data))
                self.verify()
                st["predicate"][field] = previous
        self.bundle.write_text(json.dumps(data * 2))
        self.verify()
        names = st["subject"]
        for invalid in [
            names[:-1],
            names + [names[0]],
            names[:3] + names[-1:] * 2,
            names[:-1] + [dict(name="trailing\n", digest=dict(sha256="a" * 64))],
        ]:
            st["subject"] = invalid
            self.bundle.write_text(json.dumps(data))
            self.verify()

    def test_installer(self):
        self.bundle.write_text(json.dumps(mock_statement(self.dist, COMMIT)))
        self.assertIn("ran-installer", self.call("install-strict.sh", COMMIT, "--json"))
        self.call("install-strict.sh", COMMIT, "--source", ok=False)
        self.call("install-strict.sh", "abbrev", ok=False)
        self.bundle.write_text("[]")
        self.assertNotIn("ran-installer", self.call("install-strict.sh", COMMIT, ok=False))
        self.assertEqual(list(self.root.glob("milvus-verified.*")), [])

    def test_linux_downloads(self):
        import shutil

        arm = ASSET.replace("amd64", "arm64")
        (self.dist / ASSET).write_bytes(bytes(152472) + b"x" * 100)
        (self.dist / arm).write_bytes(bytes(148608) + b"a" * 100)
        manifest(self.dist, "SHA256SUMS", ["install.sh", ASSET])
        pin = manifest(self.dist, "SHA256SUMS.all",
                       ["install.sh", ASSET, arm, "SHA256SUMS", "NOTICE.txt"])
        self.bundle.write_text(json.dumps(mock_statement(self.dist, COMMIT)))
        archive = {p.name: digest(p) for p in self.dist.iterdir()}
        release = self.root / "release"
        shutil.copytree(HERE, release / "signing")
        script = release / "stage-linux.sh"
        shutil.copyfile(HERE.parent / script.name, script)
        (release / "approved-manifest.sha256").write_text(pin + "\n")

        out = self.root / "linux downloads"
        x86 = self.root / "milvus-amd64.run"
        arm64 = self.root / "milvus-arm64.run"
        x86.write_bytes(b"launcher" + b"x" * 100)
        arm64.write_bytes(b"launcher" + b"a" * 100)
        approved = release / "linux-installers.sha256"
        approved.write_text("".join(f"{digest(p)}  {p.name}\n" for p in (x86, arm64)))

        self.call(script, self.dist, COMMIT, x86, arm64, out)
        self.assertEqual({p.name for p in out.iterdir()}, {x86.name, arm64.name, "SHA256SUMS"})
        self.assertEqual((out / "SHA256SUMS").read_bytes(), approved.read_bytes())
        for p in (x86, arm64):
            self.assertEqual(digest(p), digest(out / p.name))
        self.call(script, self.dist, COMMIT, x86, arm64, out, ok=False)
        self.assertEqual(archive, {p.name: digest(p) for p in self.dist.iterdir()})

        arm64.write_bytes(b"different" + b"a" * 100)
        self.call(script, self.dist, COMMIT, x86, arm64, self.root / "wrong-stub", ok=False)
        arm64.write_bytes(b"changed payload" + b"z" * 100)
        self.call(script, self.dist, COMMIT, x86, arm64, self.root / "bad", ok=False)
        self.assertFalse((self.root / "bad").exists())

    def test_draft_round_trip(self):
        import shutil

        script = self.root / "release/signing"
        script.mkdir(parents=True)
        for f in ["draft.sh", "policy.sh", "verification.jq", "verify-release.sh"]:
            shutil.copyfile(HERE / f, script / f)
        (script.parent / "approved-manifest.sha256").write_text(self.pin + "\n")
        cli = self.root / "bin/gh"
        cli.rename(cli.with_name("verify"))
        cli.write_text("""#!/usr/bin/python3
import hashlib, json, os, shutil, sys
from pathlib import Path
cmd = sys.argv[1:]
if cmd[0] == 'attestation':
    os.execv(str(Path(sys.argv[0]).with_name('verify')),sys.argv)
draft = Path(os.environ["FAKE_DRAFT"])
if cmd[0] == 'api':
    print(os.environ['GITHUB_SHA'])
elif cmd[1] == 'view':
    files = [dict(name=f.name,state="uploaded",size=f.stat().st_size,
        digest="sha256:"+hashlib.sha256(f.read_bytes()).hexdigest()) for f in draft.iterdir()]
    print(json.dumps(dict(databaseId=5,isDraft='PUBLISHED' not in os.environ,
        tagName=cmd[2],assets=files)))
elif cmd[1] == 'download':
    for f in draft.iterdir():
        shutil.copyfile(f, Path(cmd[-1])/f.name)
elif cmd[1] == 'upload':
    assert Path(cmd[3]).name == 'bundle.jsonl' and not (draft/'bundle.jsonl').exists()
    shutil.copyfile(cmd[3], draft/'bundle.jsonl')
else:
    raise SystemExit('unexpected gh call')
""")
        cli.chmod(0o700)
        out = self.root / "outputs"
        dest = self.root / "download"
        env = dict(
            GITHUB_REPOSITORY=REPO,
            GITHUB_REF=REF,
            GITHUB_EVENT_NAME="push",
            GITHUB_SHA=COMMIT,
            GITHUB_OUTPUT=str(out),
            FAKE_DRAFT=str(self.dist),
        )
        self.call(script / "draft.sh", "fetch", dest, ok=False, PUBLISHED="yes", **env)
        self.call(script / "draft.sh", "fetch", dest, **env)
        self.assertEqual(out.read_text(), f"approval={self.pin}\ndraft-id=5\n")
        (dest / "bundle.jsonl").write_text(json.dumps(mock_statement(dest, COMMIT)))
        self.call(script / "draft.sh", "attach", dest, ok=False, DRAFT_ID="3", **env)
        self.call(
            script / "draft.sh", "attach", dest, ok=False, DRAFT_ID="5", PUBLISHED="yes", **env
        )
        changed = self.dist / "NOTICE.txt"
        prev = changed.read_bytes()
        changed.write_text("unapproved content")
        self.call(script / "draft.sh", "attach", dest, ok=False, DRAFT_ID="5", **env)
        changed.write_bytes(prev)
        self.assertFalse(self.bundle.exists())
        self.call(script / "draft.sh", "attach", dest, DRAFT_ID="5", **env)
        self.assertEqual(self.bundle.read_bytes(), (dest / self.bundle.name).read_bytes())
        self.call(script / "draft.sh", "attach", dest, ok=False, DRAFT_ID="5", **env)

    def test_prepare(self):
        # No git commit or credential is needed. Simulate a runner's HEAD.
        git = self.root / "bin/git"
        git.write_text(f"#!/bin/sh\necho {COMMIT}\n")
        git.chmod(0o700)
        out = self.root / "output"
        env = dict(
            GITHUB_REPOSITORY=REPO,
            GITHUB_REPOSITORY_ID="1519140513",
            GITHUB_REPOSITORY_OWNER_ID="53512883",
            GITHUB_EVENT_NAME="push",
            GITHUB_REF=REF,
            ML_WORKFLOW_REF=WORKFLOW,
            ML_WORKFLOW_SHA=COMMIT,
            ML_RUNNER_ENVIRONMENT="github-hosted",
            GITHUB_SERVER_URL="https://github.com",
            GITHUB_SHA=COMMIT,
            GITHUB_OUTPUT=str(out),
            RUNNER_TEMP=str(self.root),
            APPROVED_SHA256=self.pin,
            RELEASE_DIR=str(self.dist),
        )
        for field in set(env) - {"GITHUB_OUTPUT"}:
            with self.subTest(field=field):
                self.call("attest/prepare.sh", ok=False, **{**env, field: "wrong"})
        self.call("attest/prepare.sh", **env)
        subjects = Path(out.read_text().strip().split("=", 1)[1])
        self.assertEqual(
            subjects.read_bytes(),
            (self.dist / "SHA256SUMS.all").read_bytes() + f"{self.pin}  SHA256SUMS.all\n".encode(),
        )


if __name__ == "__main__":
    unittest.main()
