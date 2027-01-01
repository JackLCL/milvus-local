# Upgrade Milvus Local on Linux

Run `milvus version` to identify your installation. **Already on v3.0.8-local.3?** The short-name installers contain the same database executable. No upgrade is needed.

Upgrades are manual. On the published .3 build, `milvus update` prints `current` without checking GitHub. The `local.run` argument shown in its help accepts legacy scripts only. Do not pass `milvus-amd64.run` or `milvus-arm64.run` to `milvus update`.

## Upgrade from v3.0.8-local.2 to v3.0.8-local.3

Use this procedure for a single local instance on the **same Linux host and CPU architecture**. It keeps the original executable and instance intact. Both builds use Milvus Core 3.0.8. The installer refuses to overwrite an older executable (`conflict`), and a new executable cannot take over the old instance directory (`home_conflict`).

Back up important data with [Milvus Backup](milvus-backup.md) first. Allow enough disk space for a second copy of the data, the new executable and the download. Keep clients paused until you have checked the new instance. Never run both copies at once.

## Prepare the new executable

Download the matching `.run` file from the [Linux release](https://github.com/JackLCL/milvus-local/releases/tag/v3.0.8-local.3.linux.1) and [verify it](../release/signing/README.md#verify-a-manual-download) before running it. Start a dedicated Bash session in the download directory. These steps assume the standard .2 executable location. If you use a custom instance, set its existing `MILVUS_LOCAL_HOME` before you begin.

```bash
set -euo pipefail
umask 077
old=${MILVUS_LOCAL_HOME:-"$HOME/.milvus"}
old_bin="$HOME/.local/bin/milvus"
printf 'Original instance  %q\nOriginal executable  %q\n' "$old" "$old_bin"
"$old_bin" version
"$old_bin" status --json
```

Confirm the .2 version, data path and current endpoint. Keep the same shell for the remaining commands. The following step extracts the .3 executable without starting a database.

```bash
case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64|arm64) arch=arm64 ;;
  *) exit 1 ;;
esac
package="./milvus-$arch.run"
next=$(mktemp -d "$HOME/.milvus-v3.XXXXXXXX")
printf 'New instance directory  %s\n' "$next"
stage=$(mktemp -d "$HOME/.milvus-bin.XXXXXXXX")
printf 'New executable  %s/milvus\n' "$stage"
chmod 700 "$package"
"$package" "$stage/milvus"
```

## Copy the stopped instance

Pause writes and stop any service manager that would restart Milvus. Confirm that `status` reports `stopped` before copying anything.

```bash
"$old_bin" stop
"$old_bin" status --json
```

The first .3 status check prepares an empty instance without starting it. Copy the entire stopped data directory, including hidden files. Leave `current`, runtime files and locks in the old directory.

```bash
export MILVUS_LOCAL_HOME="$next"
export PATH="$stage:$PATH"
milvus status
cp -a -- "$old/data/." "$next/data/"
if [[ -f "$old/current/configs/user.yaml" ]]; then
  install -m 600 "$old/current/configs/user.yaml" "$next/config.yaml"
fi
milvus config validate
milvus config show
```

Check the [configuration](configuration.md) before starting. Keep authentication settings and any required environment variables. Review absolute paths, `proxy.port` and `log.level`. A YAML port can now override the remembered port. To keep using that remembered port, remove the YAML key. Fix any validation errors in the new file before continuing. If a copy failed, start again with a fresh directory.

## Verify and keep the new instance

```bash
milvus
milvus status --json
milvus restart
```

Check the endpoint, authentication, collection names, row counts and a known vector search before resuming writes. For optional language models on ARM64, see [resource setup](../release/README.md#optional-features).

In the same Bash session, print the two lines to save in your Bash profile. Copy the **output** into your profile to select .3 in future terminals. Keep both directories.

```bash
printf 'export MILVUS_LOCAL_HOME=%q\nexport PATH=%q:$PATH\n' "$next" "$stage"
```

## Roll back

**Writes made on .3 stay in the new instance.** Preserve them before reverting. Rollback returns to the original data at the time of the copy. Never copy a running data directory over the original.

Pause clients. Run these commands in the original upgrade shell. For a new Bash session, first restore `old` and `old_bin` from the original paths you recorded above, and activate the two .3 exports to stop the correct server.

```bash
set -euo pipefail
test -x "$old_bin" && test -d "$old/data" || exit 1
milvus status --json
milvus stop
MILVUS_LOCAL_HOME="$old" "$old_bin"
MILVUS_LOCAL_HOME="$old" "$old_bin" status --json
```

Remove the two .3 profile entries if you added them. Open a fresh terminal with the original settings and verify the endpoint and data before resuming writes.
