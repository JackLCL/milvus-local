# Signed release verification for Linux x86-64 and ARM64

These tools cover Milvus Local v3.0.8-local.3. The standard installer checks package bytes using its embedded digest. Strict verification also checks who authorized those bytes and which source revision contained the release policy.

## Verify before installing

Start in a source checkout you trust independently. Obtain the full 40-character release commit from a trusted maintainer channel or independently reviewed Git history. Check that your verifier comes from that revision. Never execute verification code or import a root of trust supplied with unverified downloads.

For the optional strict path use Bash 4+, standard GNU tools, curl, and a trusted GitHub CLI. We checked the CLI verification flags with an independently signed test fixture on gh 2.91.0 and 2.106.0. Set `TRUSTED_COMMIT` to that full commit and run one command.

```bash
bash release/signing/install-strict.sh "$TRUSTED_COMMIT" --json
```

The command chooses the installer and self-extracting package for the host CPU. It uses the original [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3). It verifies the exact signed subject set against `SHA256SUMS.all`, then checks all installation inputs locally before invoking `install.sh` on x86-64 or `install-arm64.sh` on ARM64. Optional assets are covered by the statement, but their contents are only checked when you run the full verification command. A failed signature check stops installation. There is no login prompt or alternate unsigned download.

## Verify a manual download

The [Linux downloads](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux) and [signed archive](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3) contain identical `.run` files. The downloads page lists both package hashes in a convenience `SHA256SUMS` extracted from the signed `SHA256SUMS.all`. The archive preserves its original `SHA256SUMS` for the x86-64 installer and package. **Keep the two checksum files in separate directories.**

Use the trusted checkout and `TRUSTED_COMMIT` described above. Put your downloaded `.run` in a new directory named by `DIST`. From the signed archive, add `SHA256SUMS`, `SHA256SUMS.all`, `bundle.jsonl` and the installer for your CPU to that directory. Run the matching command from the checkout.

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

Keep the signed archive intact. The versioned launcher, strict verifier and optional language downloads use its original URLs. After signature verification, export the two packages and their checksums into a new directory from the complete archive.

```bash
bash release/stage-linux.sh "$DIST" "$TRUSTED_COMMIT" "$NEW_DIRECTORY"
```

Publish only these three files on the Linux download page. For this preview, `v3.0.8-local.3.linux` points to the same commit as the signing tag `v3.0.8-local.3`. Keep both tags fixed. Download both packages again and verify each against the original attestation before linking the page from the quickstart.

## Tests and evidence

```bash
bash release/signing/preflight.sh "$DIST" "$(cat release/approved-manifest.sha256)"
python3 -IBS release/signing/test_signing.py -v
```

These offline tests require Python 3.9+ and jq. They simulate transport and GitHub CLI responses. They exercise fail-closed decisions, draft handling and the subject set, without obtaining credentials or generating any signature. To separately exercise the actual CLI without credentials, provide the official [GitHub CLI fixture directory](https://github.com/cli/cli/tree/6fffc2e66ae990a5f01697c6f52b9ff7190be32f/pkg/cmd/attestation/test/data) and an independently refreshed trust root.

```bash
bash release/signing/test-gh.sh "$CLI_FIXTURES" "$MILVUS_TRUSTED_ROOT"
```

After actual publication, run the following from a trusted checkout on a clean Linux x86-64 host with Python 3.9+, curl, GNU tools and gh. Use a new output directory.

```bash
python3 -IBS release/signing/accept-public.py "$TRUSTED_COMMIT" "$OUTPUT_DIR"
```

The check downloads the published installer twice with anonymous HTTPS, verifies signatures, checks a single service in a temporary HOME, compares repeated installation and process identity, exercises strong reads and vector search, restarts, checks persisted rows and stops. It writes `external/public_install.log` and only creates `external/public_install.json` on success. Validate those records against the independently approved engine and package SHA-256 values using the [external acceptance checker](../../experiments/c2_acceptance/external.py). A local rehearsal cannot establish public availability.
