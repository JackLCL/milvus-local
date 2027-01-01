package main

import (
	"net"
	"os"
	"path/filepath"
	"strings"
)

const (
	startUsage   = "milvus [--config FILE] [--json]"
	statusUsage  = "milvus status [--json]"
	stopUsage    = "milvus stop [--json]"
	restartUsage = "milvus restart [--config FILE] [--json]"
	updateUsage  = "milvus update [--json]"
	upgradeGuide = "https://github.com/JackLCL/milvus-local/blob/main/docs/upgrade.md"
	updateHint   = "Upgrades are manual. This command does not check for or install updates.\n" + upgradeGuide
	usage        = startUsage + "\n" + statusUsage + "\n" + stopUsage + "\n" + restartUsage + `
milvus logs [-f | --follow | --json]
milvus config <show|validate|set|edit|reset> [--json]
milvus version [--json]
` + updateUsage + `
milvus uninstall [--json]`
)

// Keep help available even before installing or while another command owns
// the instance lock.
func helpText(args []string) string {
	flag := func(s string) bool { return s == "-h" || s == "--help" }
	if len(args) == 1 && (flag(args[0]) || args[0] == "help") {
		return usage + `

Run milvus to start or reuse the local server. The default endpoint is http://127.0.0.1:19530.
Use milvus --json for startup details or milvus status --json to inspect the server.
Set MILVUS_LOCAL_PORT=auto to select a free port if the SDK port is busy.
Use milvus config --help for YAML settings.`
	}
	if len(args) == 2 {
		var name string
		switch {
		case args[0] == "help":
			name = args[1]
		case flag(args[1]):
			name = args[0]
		}
		switch name {
		case "config":
			return configHelp
		case "logs":
			return "milvus logs [--json] shows the last 80 lines (up to 64 KiB). Use milvus logs -f or --follow to stream until Ctrl-C."
		case "start":
			return startUsage + "\nRun milvus to start or reuse the local server. Use milvus --json for details.\nUse --config for one launch while stopped."
		case "status":
			return statusUsage + "\nCheck readiness and the endpoint. Use --json for the PID, versions, data directory and log path."
		case "stop":
			return stopUsage + "\nShut down cleanly and keep your data."
		case "restart":
			return restartUsage + "\nRestart the same instance. Use --config for this launch only."
		case "update":
			return updateUsage + "\n" + updateHint
		}
	}
	return ""
}

// A caller installing outside PATH can invoke this path directly without
// parsing the human-readable installer log. Advertise the stable link only
// while it still resolves to the running executable.
func (a install) cliPath() string {
	exe, err := os.Executable()
	if err != nil || !filepath.IsAbs(exe) {
		return ""
	}
	if a.root != "" {
		if link, err := a.binPath(); err == nil {
			if actual, e := os.Stat(link); e == nil {
				if here, e := os.Stat(exe); e == nil && os.SameFile(here, actual) {
					return link
				}
			}
		}
	}
	return exe
}

// The installer may have started Milvus before the CLI is on PATH.
func (a install) portRetry(cfg *launchConfig) string {
	quote := func(s string) string { return "'" + strings.ReplaceAll(s, "'", "'\\''") + "'" }
	cmd := "milvus"
	if path := a.cliPath(); path != "" {
		cmd = quote(path)
	}
	if cfg.path != "" && cfg.path != a.configPath() {
		cmd += " --config " + quote(cfg.path)
	}
	return "MILVUS_LOCAL_PORT=auto " + cmd
}

// The maximum number of skipped ports is three. Never change the persistent
// endpoints for S3 or the single embedded etcd member to resolve an SDK clash.
func (c instance) alternateProxy() (net.Listener, error) {
	for {
		l, err := net.Listen("tcp4", "127.0.0.1:0")
		if err != nil {
			return nil, err
		}
		switch l.Addr().(*net.TCPAddr).Port {
		case c.S3, c.Etcd, c.Peer:
			defer l.Close()
		default:
			return l, nil
		}
	}
}
