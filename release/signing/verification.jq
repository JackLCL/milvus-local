# Only verificationResult comes from gh's successful verification. Reject missing fields.
if length != 1 then error("expected one verified attestation") else .[0].verificationResult end
| .signature.certificate as $cert
| .statement as $s
| if (
  ($cert.sourceRepositoryIdentifier | tostring) == "1519140513" and
  ($cert.sourceRepositoryOwnerIdentifier | tostring) == "53512883" and
  $cert.sourceRepositoryVisibilityAtSigning == "public" and
  $cert.sourceRepositoryURI == "https://github.com/JackLCL/milvus-local" and
  $cert.buildSignerURI == $cert.subjectAlternativeName and
  $cert.buildConfigURI == $cert.subjectAlternativeName and
  $cert.runnerEnvironment == "github-hosted" and $cert.buildTrigger == "push" and
  $cert.buildSignerDigest == "@COMMIT@" and
  $cert.sourceRepositoryDigest == "@COMMIT@" and
  $cert.sourceRepositoryRef == "refs/tags/v3.0.8-local.3" and
  $cert.subjectAlternativeName == "https://github.com/JackLCL/milvus-local/.github/workflows/release.yml@refs/tags/v3.0.8-local.3" and
  (.verifiedTimestamps | length) >= 1 and
  $s.predicateType == "https://github.com/JackLCL/milvus-local/releases/attestation/v1" and
  $s.predicate == {
    "kind":"verified-release", "build":"external-build", "manifest":"SHA256SUMS.all",
    "manifestSha256":"@MANIFEST@", "tag":"v3.0.8-local.3", "releaseCommit":"@COMMIT@"
  } and
  ($s.subject | length) >= 4 and ($s.subject | length) <= 1024 and
  all($s.subject[]; (.digest | keys) == ["sha256"] and
     (.digest.sha256 | test("\\A[a-f0-9]{64}\\z")) and
     (.name | test("\\A[A-Za-z0-9][A-Za-z0-9._+-]{0,199}\\z")))
) then ($s.subject | map(.digest.sha256 + "  " + .name) | join("\n"))
  else error("unapproved release identity, policy or subjects") end
