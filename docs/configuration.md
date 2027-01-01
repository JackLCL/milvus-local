# Configure Milvus Local

Run `milvus version` to check the **Local** revision. Both builds use Milvus Core 3.0.8. The [one-line installer](../README.md#install-and-start) delivers the .2 preview. The .3 development build adds a stable configuration file, configuration commands and live log streaming.

## Configure the published preview

On **v3.0.8-local.2**, start Milvus once, then create or edit `~/.milvus/current/configs/user.yaml`. Use just the native keys you want to change. For example, this limits the dimension of new vector fields.

```yaml
proxy:
  maxDimension: 4096
```

Run `milvus restart` to load the file. Use `MILVUS_LOCAL_PORT=29530 milvus restart` to change the port. In this release the launcher sets the port and log level itself. Keep a copy of `user.yaml` outside the version directory before uninstalling or switching builds.

## Try the development build

Build the [current source](../BUILD.md) with `make build` on Linux x86-64. From the checkout, use the resulting `out/milvus` in a separate, private instance. The following commands affect the current shell.

```bash
export PATH="$PWD/out:$PATH"
export MILVUS_LOCAL_HOME="$(mktemp -d "$HOME/.milvus-dev.XXXXXXXX")"
milvus version
milvus config set proxy.port 29530
milvus
```

Choose a free port. Keep the printed data directory and use the same `MILVUS_LOCAL_HOME` for every command, including `stop`. In a new shell, set the variable to that existing instance directory instead of creating another one. The preview enforces build ownership of the instance. To move data between builds, use [Milvus Backup](milvus-backup.md#move-to-another-instance) and verify the copy before retiring the original. Keep the previous binary and instance intact.

## Use native YAML

On **v3.0.8-local.3**, the default file is `~/.milvus/config.yaml`, or `$MILVUS_LOCAL_HOME/config.yaml` when you set an instance directory. Start with `milvus config edit` or create the file yourself in the private instance directory. For a fresh instance, the directory may initially contain only `config.yaml`.

```yaml
proxy:
  port: 29530
  maxDimension: 4096
log:
  level: info
```

```bash
milvus config validate
milvus config show
milvus restart
milvus config show --active
milvus status --json
```

The CLI reads the file at startup. Edits stay pending until you restart. The engine receives a private copy of your YAML and reads its native parameter names, mappings and lists. Local removes this copy on clean shutdown. The installed `current/configs/milvus.yaml` is the reference template. Keep your changes in your own file.

### Bring a configuration from Docker

Use the file you previously mounted into the container. Check host paths, credentials and network settings first. An ordinary [Milvus 3.0.8 configuration](https://github.com/milvus-io/milvus/blob/5cb562accd9a7228bda1a4310f00171f3aee2547/configs/milvus.yaml) is valid input. Compose service definitions and environment files have different formats.

```bash
milvus config validate --config ./milvus.yaml
milvus config show --config ./milvus.yaml
milvus restart --config ./milvus.yaml
```

When the server is stopped, run `milvus --config ./milvus.yaml`. If the server is already running, `milvus` reuses the process and `milvus --config ./milvus.yaml` returns an error. Use `milvus restart --config ./milvus.yaml` to apply the file.

Existing scripts that call `milvus start` continue to work with the same options as `milvus`.

**The selected file replaces the usual `config.yaml` for that launch.** Include any required authentication settings in it. A plain `milvus restart` returns to the usual file. To keep the settings, use `milvus config edit` to save them in the instance configuration. Use a regular file of at most 4 MiB with a single YAML mapping. The CLI rejects symlinks, duplicate keys and ambiguous combinations such as a nested `proxy.port` and a literal `proxy.port` in the same file.

## Manage settings from the CLI

| Operation | Behavior |
|---|---|
| `milvus config show` | Preview the next launch using the current environment. |
| `milvus config show --active` | Read the running instance's launch snapshot. This excludes changes made later through the server's management APIs. |
| `milvus config set proxy.maxDimension 4096` | Update one dotted key in `config.yaml`. Values can be YAML scalars or lists. Existing comments are retained where possible. |
| `milvus config edit` | Edit a private copy with `VISUAL`, then `EDITOR`, then `vi` in order of preference. Failed edits leave the original intact. If another command updates the file, reopen the editor to retry. |
| `milvus config validate` | Check syntax, key collisions and selected values and Local requirements. Milvus performs additional checks during startup. |
| `milvus config reset` | Save the existing file as `config.yaml.bak-*` and remove the original. Preserves data, the older `user.yaml` and environment settings. |

Both views show explicit overrides and resolved port, log level and authorization state. They omit untouched upstream defaults. Add `--json` for scripts. The response includes `config_file`, a `config` object with dotted keys for `show`, and any warnings. Use `milvus status --json` for readiness and the actual endpoint. Monitor the last 80 lines and subsequent output with `milvus logs -f` or `milvus logs --follow`. Ctrl-C exits the viewer. Continuous output does not support `--json`.

`set` and `edit` validate before replacing the file. `restart` checks the configuration and probes a different fixed port before stopping the running instance. Invalid YAML and a busy fixed port leave the old server running. Runtime failures, including a port taken between the check and bind, can still prevent startup. Check `milvus logs`, fix the file and run `milvus`.

## Precedence and limits

For ordinary engine settings, the selected YAML file overrides the older `current/configs/user.yaml`, which overrides the bundled defaults. The launcher supplies these additional settings.

- **Port.** An explicit numeric `MILVUS_LOCAL_PORT` takes precedence over `proxy.port`. A YAML port temporarily overrides the remembered port (initially 19530). Resetting the file restores that previous port. `MILVUS_LOCAL_PORT=auto` permits choosing a free port on conflict. Use the endpoint printed by the CLI.
- **Logs.** Set `log.level` to `trace`, `debug`, `info`, `warn`, `error`, `panic` or `fatal`. The Local default is `warn`.
- **Authentication.** The launcher's existing `COMMON_SECURITY_AUTHORIZATIONENABLED` choice persists across restarts. An explicit environment setting and a remembered opt-in take priority over YAML. `COMMON_SECURITY_DEFAULTROOTPASSWORD` is a startup input, never saved to instance metadata. Keep credentials in private files or protected environment variables. The CLI masks common credential fields in configuration summaries. Treat all output as potentially sensitive.
- **Local services.** Local binds to loopback, shares the SDK and HTTP port, and runs embedded etcd, an object store and Woodpecker. It overrides managed settings such as `mq.type`, `etcd.endpoints`, `minio.address` and internal listener ports. File validation reports these keys and `config set` rejects direct changes to them. Incompatible settings such as a separate REST port, disabling HTTP, enabling TLS on Local endpoints or changing storage namespaces fail validation.
- **Isolation.** Local passes only selected environment settings to the engine. Arbitrary Docker environment variables do not automatically override YAML. Keep the instance directory private. Leave `data/instance.json` and `run/` to the launcher.
