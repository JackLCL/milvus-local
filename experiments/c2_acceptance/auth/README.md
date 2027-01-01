# Compare authentication and authorization with Standalone

After [preparing the test host](../README.md#prepare-the-test-host), run the following command from the repository root. An optional first argument sets the output directory. The default is `.cache/accept/auth`.

```bash
bash experiments/c2_acceptance/auth/run.sh
```

The suite reuses the [administration suite](../admin/README.md) for image and executable checks, the Compose fixture and gRPC interception. It uses isolated networks, temporary home directories and a fresh Compose project. Each endpoint gets random administrative and user passwords. Cleanup removes the test configuration and data. Existing instance credentials stay untouched.

## What the suite checks

1. Local initializes a temporary home with `milvus status --json`. The test sets `common.security.authorizationEnabled` and a temporary `defaultRootPassword` in `~/.milvus/current/configs/user.yaml`. The CLI has no dedicated authorization flag. The test starts Local with `milvus --json` and checks the authenticated REST endpoint independently.
2. Compose starts Milvus 3.0.8 with equivalent environment variables and the default RocksMQ. On each server, PyMilvus creates two collections, two ordinary users and a restricted role. The generated gRPC client checks anonymous requests, visible rows before and after grants, denied access across users and collections, denied deletes, revoked permissions, renewed grants and role removal. REST probes list collections with and without credentials.
3. The test separately records Local CLI exit codes, elapsed time through collection of the child result, readiness, shutdown and sampled HTTP collection-list responses. A second empty home checks `COMMON_SECURITY_AUTHORIZATIONENABLED=true`, authenticated access, repeat startup and a restart without the environment override.

## Results

Read `summary.json` and retain the matching `run-*` directory. All three conditions must hold for exit code 0.

| Field | Required evidence |
| --- | --- |
| `auth_ok` | The two servers match on 18 successful operations, nine expected rejections and the set of RPCs used. |
| `cli_ok` | Local starts successfully, reports ready on startup and status, and stops cleanly. |
| `env_override_effective` | Anonymous calls are denied and authenticated calls succeed both before and after restart. |

Exit code 1 indicates a fixture or execution error. Code 2 indicates a completed comparison with a failed check. Coverage is limited to the scenarios above. It does not establish every privilege boundary, administrative port policy, TLS behavior or storage isolation.

For implementation details, see `post`, `probe` and `wait` in [process.go](../../../cmd/milvus/process.go) and `prepare` in [config.go](../../../cmd/milvus/config.go).
