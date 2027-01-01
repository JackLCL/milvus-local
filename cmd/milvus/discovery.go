package main

import (
	"net"
	"os"
	"path/filepath"
)

// Keep help available even before installing or while another command owns
// the instance lock. A request for transfer help must never fetch a tool.
func helpText(args []string) string {
	flag := func(s string) bool { return s == "-h" || s == "--help" }
	if len(args) == 1 && (flag(args[0]) || args[0] == "help") {
		return usage + "\n\nRun milvus to start or reuse a local server. Default endpoint is http://127.0.0.1:19530.\n" +
			"Use milvus --json for the CLI path, endpoint, PID and readiness.\nSet MILVUS_LOCAL_PORT=auto to select a free port if the SDK port is busy.\n" +
			"Use milvus status --json to check it and milvus stop to shut down safely.\n" +
			"Use milvus config --help for YAML settings and milvus backup --help for data transfers."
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
		case "start", "restart", "up":
			return "milvus [start|restart|up] [--config FILE] [--json]\nUse --config for this launch only. Run milvus config --help for persistent settings."
		case "backup", "restore", "migrate":
			return transferHelp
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
