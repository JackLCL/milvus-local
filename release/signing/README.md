# Signed release verification for Linux x86-64 and ARM64

These tools cover Milvus Local v3.0.8-local.3. The standard installer checks package bytes using its embedded digest. Strict verification also checks who authorized those bytes and which source revision contained the release policy.

## Verify a manual download

Download [SHA256SUMS](https://github.com/JackLCL/milvus-local/releases/download/v3.0.8-local.3.linux.1/SHA256SUMS) into a clean directory with the matching `milvus-amd64.run` or `milvus-arm64.run`. Run this command there before installing.

```bash
sha256sum --check --ignore-missing SHA256SUMS
```

Look for `OK` beside the filename you downloaded. This checks file integrity against the manifest. To verify the publisher and release workflow independently, also check the signature below.

### Verify the installer signature

The [manual installers](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux.1) have a separate attestation for the new launchers. The database executable inside each package is unchanged. Use a trusted checkout of `v3.0.8-local.3.linux.1` and confirm the [installer commit](https://github.com/JackLCL/milvus-local/commit/2a7d4189544659731103f4c504d2eaaffc795b52) independently. Set `INSTALLER_COMMIT` to its full SHA. With an authenticated GitHub CLI, run the command for your file before launching it.

```bash
INSTALLER_COMMIT=2a7d4189544659731103f4c504d2eaaffc795b52
bash release/signing/verify-linux.sh "$HOME/Downloads/milvus-amd64.run" "$INSTALLER_COMMIT"
```

```bash
INSTALLER_COMMIT=2a7d4189544659731103f4c504d2eaaffc795b52
bash release/signing/verify-linux.sh "$HOME/Downloads/milvus-arm64.run" "$INSTALLER_COMMIT"
```

The same command accepts the release's `SHA256SUMS`. For offline use, transfer the verified installer or set `MILVUS_INSTALLER_BUNDLE` to the attestation bundle and `MILVUS_TRUSTED_ROOT` to the independently refreshed root described below.

## Verify the curl installation

Start in a source checkout you trust independently. Obtain the full 40-character release commit from a trusted maintainer channel or independently reviewed Git history. Check that your verifier comes from that revision. Never execute verification code or import a root of trust supplied with unverified downloads.

For the optional strict path use Bash 4+, standard GNU tools, curl, and a trusted GitHub CLI. We checked the CLI verification flags with an independently signed test fixture on gh 2.91.0 and 2.106.0. Verify the [original v3.0.8-local.3 commit](https://github.com/JackLCL/milvus-local/commit/4298071bebd5e843fcd9234f74519804c523599e) independently.

```bash
TRUSTED_COMMIT=4298071bebd5e843fcd9234f74519804c523599e
bash release/signing/install-strict.sh "$TRUSTED_COMMIT" --json
```

The command chooses the installer and self-extracting package for the host CPU. It uses the original [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3). It verifies the exact signed subject set against `SHA256SUMS.all`, then checks all installation inputs locally before invoking `install.sh` on x86-64 or `install-arm64.sh` on ARM64. Optional assets are covered by the statement, but their contents are only checked when you run the full verification command. A failed signature check stops installation. There is no login prompt or alternate unsigned download.

### Verify an original versioned extractor

The [original Linux packages](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux) and [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3) contain the long, versioned filenames used by the curl and strict installers. Keep the archive's original `SHA256SUMS` separate from the new download checksums.

Use the original trusted checkout and `TRUSTED_COMMIT` described above. Put your downloaded `.run` in a new directory named by `DIST`. From the signed archive, add `SHA256SUMS`, `SHA256SUMS.all`, `bundle.jsonl` and the installer for your CPU to that directory. Run the matching command from the checkout.

```bash
# Linux x86-64 with install.sh
bash release/signing/verify-release.sh --runtime-only "$DIST" "$TRUSTED_COMMIT" "$(cat release/approved-manifest.sha256)"
```

```bash
# Linux ARM64 with install-arm64.sh
bash release/signing/verify-release.sh --arm64-runtime-only "$DIST" "$TRUSTED_COMMIT" "$(cat release/approved-manifest.sha256)"
```

## Verify the full archive

For a full local copy, put all 16 assets from the signed archive in a separate flat directory. The automatically generated GitHub source archives are outside this asset set. Verify every file, optionally supplying the independently reviewed manifest digest as the third argument.

```bash
bash release/signing/verify-release.sh "$DIST" "$TRUSTED_COMMIT" "$(cat release/approved-manifest.sha256)"
```

The [GitHub CLI verifier](https://cli.github.com/manual/gh_attestation_verify) accepts a local bundle without logging in. It may refresh trust metadata over the network. For [offline verification](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/verify-attestations-offline), use a separate trusted, connected machine to run the following command.

```bash
gh attestation trusted-root > trusted-root.jsonl
```

Transfer that file through an authenticated channel. Set `MILVUS_TRUSTED_ROOT` to its absolute path outside the assets directory and run the full verification command. Refresh the trust data regularly.

## Maintainer procedure

1. Assemble a flat, private directory. Keep the original two lines of `SHA256SUMS` for `install.sh` and `milvus-local-v3.0.8-local.3-linux-amd64.run`, in that order. These two lines are for x86-64 compatibility. Both CPU architectures use the full manifest for signed verification. Include each distributable file, including `SHA256SUMS`, in `SHA256SUMS.all`. Exclude `SHA256SUMS.all` itself and the later `bundle.jsonl`. Use lowercase SHA-256, two spaces, a safe basename, and LF per line. Only names matching `[A-Za-z0-9][A-Za-z0-9._+-]{0,199}` are accepted. Use at most 1,023 listed files.
2. Review every file and its digest independently. Record the reviewed SHA-256 of `SHA256SUMS.all` as a single lowercase hexadecimal line with a final LF in `release/approved-manifest.sha256` in the release commit. Do not derive the approval from a downloaded draft during signing. Avoid self-reference in generated source archives.
3. Run preflight and the offline tests below. Stage only the reviewed files and both manifests as a GitHub **draft** with the pending tag `v3.0.8-local.3`. Leave the draft unpublished. Protect the release tag against unauthorized creation or movement.
4. Once approved for issuance, push that exact tag at the reviewed commit. The [workflow](../../.github/workflows/release.yml) runs on GitHub-hosted Ubuntu. It reads the draft with the job token, verifies names, GitHub digests and local hashes, and uses [actions/attest](https://github.com/actions/attest) with OIDC. The custom predicate records verification of an externally built release. It makes no claim about compilation by this runner. **Signing can make artifact names and hashes public** through GitHub and Sigstore even while the release remains a draft.
5. The workflow validates its own statement, rechecks the draft ID and every asset, and attaches only `bundle.jsonl`. It has no publish, overwrite or delete step. Review the successful workflow and verify the complete downloaded draft before separately authorizing publication. No other process should modify or publish the draft while signing is in progress.

The verifier requires the pinned repository, numeric repository and owner IDs, public visibility, GitHub-hosted runner, GitHub OIDC issuer, exact release workflow and tag, push event, both source and signer commit digests, signed timestamp, exact custom predicate, manifest hash, and all asset names and digests. Each future release needs its own reviewed version and identity updates.

### Publish the Linux downloads

Keep the signed archive and original Linux downloads intact. Build the two manual installers from the installer revision. Check the approved digests in `release/linux-installers.sha256` and run the staging command against the complete original archive.

```bash
bash release/stage-linux.sh "$DIST" "$TRUSTED_COMMIT" "$AMD64_RUN" "$ARM64_RUN" "$NEW_DIRECTORY"
```

The script verifies the original attestation, compares the full compressed payloads and checks the reviewed hashes. Stage only the two short filenames and `SHA256SUMS` in a prerelease draft. Pushing the reviewed `v3.0.8-local.3.linux.1` tag triggers the [installer signing workflow](../../.github/workflows/linux-installers.yml). Verify all three files against that attestation before publication. Keep the original release tag fixed.

## Tests and evidence

```bash
bash release/signing/preflight.sh "$DIST" "$(cat release/approved-manifest.sha256)"
python3 -IBS release/signing/test_signing.py -v
```

These offline tests require Python 3.9+ and jq. They simulate transport and GitHub CLI responses. They exercise fail-closed decisions, draft handling and the subject set, without obtaining credentials or generating any signature. To separately exercise the actual CLI without credentials, provide the official [GitHub CLI fixture directory](https://github.com/cli/cli/tree/6fffc2e66ae990a5f01697c6f52b9ff7190be32f/pkg/cmd/attestation/test/data) and an independently refreshed trust root.

```bash
bash release/signing/test-gh.sh "$CLI_FIXTURES" "$MILVUS_TRUSTED_ROOT"
```

On each matching Linux host, exercise the verified manual installer in an isolated home.

```bash
bash installer/test-direct.sh "$VERIFIED_RUN"
```

After actual publication, run the following from a trusted checkout on a clean Linux x86-64 host with Python 3.9+, curl, GNU tools and gh. Use a new output directory.

```bash
python3 -IBS release/signing/accept-public.py "$TRUSTED_COMMIT" "$OUTPUT_DIR"
```

The check downloads the published installer twice with anonymous HTTPS, verifies signatures, checks a single service in a temporary HOME, compares repeated installation and process identity, exercises strong reads and vector search, restarts, checks persisted rows and stops. It writes `external/public_install.log` and only creates `external/public_install.json` on success. Validate those records against the independently approved engine and package SHA-256 values using the [external acceptance checker](../../experiments/c2_acceptance/external.py). A local rehearsal cannot establish public availability.
