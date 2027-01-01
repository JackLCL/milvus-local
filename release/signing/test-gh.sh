#!/usr/bin/env bash
# Exercise a separately installed gh against the CLI project's public test fixture.
# No credentials, project signature, project trust changes, or live release are involved.
set -euo pipefail
umask 077
[[ $# == 2 ]] || { echo 'usage: test-gh.sh CLI_FIXTURE_DIR TRUSTED_ROOT_FILE' >&2; exit 2; }
fixtures=$(realpath -e -- "$1")
root=$(realpath -e -- "$2")
gh=$(realpath -e -- "$(command -v gh)")
home=$(mktemp -d -- "${TMPDIR:-/tmp}/milvus-gh-test.XXXXXXXX")
trap 'rm -rf -- "$home"' EXIT
cd -- "$fixtures"
sha256sum -c - <<'FIXTURES'
cfadddd579b9fb45947530cd0e860986ec610a28f7fa6de3ef31cc051f07f761  sigstore-js-2.1.0-bundle.json
f0c641fce0310cb43208f4272dc1423153630e44ba8cdc0b5ce8466f724e0eed  sigstore-js-2.1.0.tgz
FIXTURES
commit=26d16513386ffaa790b1c32f927544f1322e4194
verify_fixture() {
    env -i HOME="$home" TMPDIR="$home" PATH=/usr/bin:/bin \
        HTTPS_PROXY=http://127.0.0.1:1 HTTP_PROXY=http://127.0.0.1:1 \
        "$gh" attestation verify sigstore-js-2.1.0.tgz --hostname github.com \
        --repo sigstore/sigstore-js --digest-alg sha512 --bundle sigstore-js-2.1.0-bundle.json \
        --custom-trusted-root "$root" --cert-oidc-issuer https://token.actions.githubusercontent.com \
        --cert-identity 'https://github.com/sigstore/sigstore-js/.github/workflows/release.yml@refs/heads/main' \
        --source-ref refs/heads/main --source-digest "$commit" --signer-digest "$1" --deny-self-hosted-runners \
        --predicate-type https://slsa.dev/provenance/v1 --format json \
        --jq '.[].verificationResult.signature.certificate.sourceRepositoryIdentifier'
}
[[ $(verify_fixture "$commit") == 495574555 ]]
if verify_fixture aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa >"$home/rejected" 2>&1; then
    echo 'wrong signer digest accepted' >&2
    exit 1
fi
printf 'Verified third-party fixture and rejected a wrong signer digest, with no login.\n'
