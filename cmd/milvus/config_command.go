package main

import (
	"bytes"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"gopkg.in/yaml.v3"
)

const configHelp = `milvus config show [--active | --config FILE] [--json]
milvus config validate [--config FILE] [--json]
milvus config set KEY VALUE [--json]
milvus config edit [--json]
milvus config reset [--json]

The default file is $MILVUS_LOCAL_HOME/config.yaml (normally ~/.milvus/config.yaml).
Show previews the next launch. Use --active for the running launch settings.
Set and edit validate before saving. Reset backs up the file. Run milvus restart to apply.
For one launch, use milvus --config FILE when stopped or milvus restart --config FILE when running.`

func printConfig(values map[string]any) error {
	enc := yaml.NewEncoder(os.Stdout)
	enc.SetIndent(2)
	if err := enc.Encode(values); err != nil {
		return err
	}
	return enc.Close()
}

func safeValue(key string, value any) any {
	key = strings.ToLower(key)
	for _, part := range []string{"password", "secret", "credential", "accesskey", "apikey", "token", "privatekey", "tlskey", "sasl", "bearer", "headers", "authparams", "authplugin", "authorizationheader", "connectionstring"} {
		if strings.Contains(key, part) {
			return "[redacted]"
		}
	}
	switch v := value.(type) {
	case []any:
		result := make([]any, len(v))
		for i, entry := range v {
			result[i] = safeValue(key, entry)
		}
		return result
	case map[string]any:
		m := map[string]any{}
		for k, entry := range v {
			m[k] = safeValue(paramKey(k), entry)
		}
		return m
	case map[any]any:
		return "[redacted]"
	case string:
		if strings.Contains(v, "://") && strings.Contains(v, "@") {
			return "[redacted]"
		}
	}
	return value
}

// A launch summary, not an export of secrets or an inventory of every
// upstream default. Include the values the launcher resolves itself.
func (values parameters) summary(port int, level string, auth bool) map[string]any {
	out := map[string]any{}
	for key, p := range values {
		if managedKey(key) || key == "proxyport" || key == "loglevel" || key == "commonsecurityauthorizationenabled" {
			continue
		}
		out[p.name] = safeValue(key, p.value)
	}
	out["proxy.port"] = port
	out["log.level"] = level
	out["common.security.authorizationEnabled"] = auth
	return out
}

func (a install) activeSettings() (reply, error) {
	p, err := a.owner()
	if err != nil {
		return reply{}, err
	}
	if p == nil {
		return reply{}, fail("not_running", "No server is running")
	}
	if !validSnapshot(p.ConfigDir) {
		return reply{}, fail("invalid_config", "Missing active launch settings")
	}
	values := parameters{}
	for _, name := range []string{"default.yaml", "user.yaml"} {
		data, err := readConfig(filepath.Join(a.run, p.ConfigDir, name), false)
		if err != nil {
			return reply{}, err
		}
		layer, err := parseConfig(data)
		if err != nil {
			return reply{}, err
		}
		for k, v := range layer {
			values[k] = v
		}
	}
	return reply{Status: "config", ConfigFile: p.ConfigFile, Config: values.summary(p.Port, p.LogLevel, p.RequireAuth), PID: p.PID}, nil
}

// Run an editor on a private copy. Do not hold the lifecycle lock while
// waiting for a human or interpret the editor variable as a shell command.
func (a install) editConfig(original []byte) ([]byte, error) {
	tmp, err := os.MkdirTemp(a.root, ".edit-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(tmp)
	name := filepath.Join(tmp, "config.yaml")
	if err = os.WriteFile(name, original, 0600); err != nil {
		return nil, err
	}
	editor := strings.Fields(os.Getenv("VISUAL"))
	if len(editor) == 0 {
		editor = strings.Fields(os.Getenv("EDITOR"))
	}
	if len(editor) == 0 {
		editor = []string{"vi"}
	}
	cmd := exec.Command(editor[0], append(editor[1:], name)...)
	cmd.Stdin, cmd.Stdout, cmd.Stderr = os.Stdin, os.Stderr, os.Stderr
	if err = cmd.Run(); err != nil {
		return nil, fail("editor", "Editor failed. Set VISUAL or EDITOR. The configuration was not changed")
	}
	return readConfig(name, false)
}

func (a install) configCommand(args []string) (reply, error) {
	path := a.configPath()
	r := reply{ConfigFile: path}
	if len(args) == 0 {
		return r, fail("usage", configHelp)
	}
	op, rest := args[0], args[1:]
	var original, updated []byte
	var err error
	if op == "edit" && len(rest) == 0 {
		original, err = readConfig(path, true)
		if err != nil {
			return r, err
		}
		updated, err = a.editConfig(original)
		if err != nil {
			return r, err
		}
	}
	control, err := lock(filepath.Join(a.root, "control.lock"), false)
	if err != nil {
		return r, err
	}
	defer control.Close()
	if op == "show" && len(rest) == 1 && rest[0] == "--active" {
		return a.activeSettings()
	}
	if op == "show" || op == "validate" {
		selected, e := configFlag(rest)
		if e != nil {
			return r, e
		}
		cfg, e := a.launchSettings(selected)
		if e != nil {
			return r, e
		}
		r.ConfigFile, r.Warnings = cfg.path, cfg.warnings
		if op == "show" {
			r.Status = "config"
			r.Config = cfg.params.summary(cfg.instance.Port, cfg.level, cfg.instance.RequireAuth || cfg.authEnabled)
		} else {
			r.Status = "valid"
			r.Message = "Valid configuration for the next launch: " + cfg.path
		}
		return r, nil
	}
	current, err := readConfig(path, true)
	if err != nil {
		return r, err
	}
	r.Status = "configured"
	switch {
	case op == "set" && len(rest) == 2:
		updated, err = changeSetting(current, rest[0], rest[1])
		if err != nil {
			return r, err
		}
	case op == "edit" && len(rest) == 0:
		if !bytes.Equal(original, current) {
			return r, fail("changed", "Configuration changed during editing. Reopen the editor to retry")
		}
	case op == "reset" && len(rest) == 0:
		if current == nil {
			r.Message = "No local config.yaml to reset."
			return r, nil
		}
		// A unique backup survives this reset even if the YAML is broken.
		backup, e := os.CreateTemp(a.root, "config.yaml.bak-")
		if e != nil {
			return r, e
		}
		name := backup.Name()
		if e = backup.Close(); e == nil {
			e = atomicWrite(name, current)
		}
		if e != nil {
			os.Remove(name)
			return r, e
		}
		if e = os.Remove(path); e != nil {
			return r, e
		}
		r.ConfigBackup = name
		r.Message = "Configuration reset. Backup: " + name + ". Run milvus restart to apply."
		return r, nil
	default:
		return r, fail("usage", configHelp)
	}
	cfg, err := a.checkSettings(path, updated)
	if err != nil {
		return r, err
	}
	if err = atomicWrite(path, updated); err != nil {
		return r, err
	}
	r.Warnings = cfg.warnings
	r.Message = fmt.Sprintf("Saved %s. Run milvus restart to apply.", path)
	return r, nil
}
