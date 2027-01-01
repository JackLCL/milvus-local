// Milvus Local lifecycle client. It does not stay resident after startup.
package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"syscall"
)

const version = "3.0.8"

// Keep the server/SDK version unchanged when revising the Local distribution.
const edition = version + "-local.3"
const platform = runtime.GOOS + "/" + runtime.GOARCH
const usage = `milvus [start|up|restart] [--config FILE] [--json]
milvus [stop|down|status|logs|version|backup|restore|migrate|update [local.run]|uninstall] [--json]
milvus logs [-f|--follow]
milvus config <show|validate|set|edit|reset> [--json]`

type problem struct {
	Code    string
	Message string
}

func (p *problem) Error() string { return p.Message }
func fail(code, message string, args ...any) error {
	return &problem{code, fmt.Sprintf(message, args...)}
}

type reply struct {
	ConfigFile   string         `json:"config_file,omitempty"`
	Config       map[string]any `json:"config,omitempty"`
	Warnings     []string       `json:"warnings,omitempty"`
	CLI          string         `json:"cli,omitempty"`
	Stage        string         `json:"target_prefix,omitempty"`
	Backup       string         `json:"backup,omitempty"`
	Format       string         `json:"format,omitempty"`
	Name         string         `json:"name,omitempty"`
	JobID        string         `json:"job_id,omitempty"`
	Collections  int            `json:"collections,omitempty"`
	Status       string         `json:"status"`
	Ready        bool           `json:"ready"`
	URI          string         `json:"uri,omitempty"`
	PID          int            `json:"pid,omitempty"`
	Version      string         `json:"version"`
	LocalVersion string         `json:"local_version"`
	Platform     string         `json:"platform,omitempty"`
	Data         string         `json:"data,omitempty"`
	Log          string         `json:"log,omitempty"`
	Code         string         `json:"code,omitempty"`
	Message      string         `json:"message,omitempty"`
}

type install struct {
	root, release, data, log, run string
	portableModel                 string // Derived afresh from the current portable executable.
}

func installAt(root, release string) install {
	return install{
		root: root, release: release, data: filepath.Join(root, "data"),
		log: filepath.Join(root, "logs", "milvus.log"), run: filepath.Join(root, "run"),
	}
}

// Set only by the directly executable, self-contained amd64 build.
var bareInstall func(string) (install, error)

func locate() (install, error) {
	exe, err := os.Executable()
	if err != nil {
		return install{}, err
	}
	dir := filepath.Dir(exe)
	root := filepath.Dir(filepath.Dir(dir))
	if filepath.Base(filepath.Dir(dir)) != "releases" || !marker(root) || !marker(dir) {
		if bareInstall != nil {
			return bareInstall(exe)
		}
		return install{}, fail("invalid_install", "Run the Milvus Local installer before using this client")
	}
	return installAt(root, dir), nil
}
func marker(dir string) bool {
	data, err := os.ReadFile(filepath.Join(dir, ".milvus-local"))
	return err == nil && string(data) == "milvus-local-v1\n"
}
func lock(path string, nonblock bool) (*os.File, error) {
	f, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if err != nil {
		return nil, err
	}
	flags := syscall.LOCK_EX
	if nonblock {
		flags |= syscall.LOCK_NB
	}
	if err = syscall.Flock(int(f.Fd()), flags); err != nil {
		f.Close()
		return nil, err
	}
	return f, nil
}

func (a install) command(args []string, jsonMode bool) (reply, error) {
	r := reply{Data: a.data, Log: a.log}
	action := "start"
	if len(args) > 0 && args[0] != "--config" && !strings.HasPrefix(args[0], "--config=") {
		action, args = args[0], args[1:]
	}
	switch action {
	case "up":
		action = "start"
	case "down":
		action = "stop"
	case "logs":
		if len(args) == 1 && (args[0] == "--follow" || args[0] == "-f") {
			if jsonMode {
				return r, fail("usage", "Use logs --follow without --json")
			}
			r.Status = "follow"
			return r, a.followLogs()
		}
	case "config":
		return a.configCommand(args)
	}
	var configFile string
	if action == "start" || action == "restart" {
		var err error
		configFile, err = configFlag(args)
		if err != nil {
			return r, err
		}
		args = nil
	}
	transfer := action == "backup" || action == "migrate" || action == "restore"
	if !transfer && len(args) > 0 && !(action == "update" && len(args) == 1) {
		return r, fail("usage", usage)
	}
	// Legacy script installers have a different interface from self-extracting ELF packages.
	if action == "update" && len(args) == 1 {
		file, err := filepath.Abs(args[0])
		if err != nil {
			return r, err
		}
		if !strings.HasSuffix(file, ".run") {
			return r, fail("usage", "Expected a trusted local .run file")
		}
		f, err := os.Open(file)
		if err != nil {
			return r, err
		}
		var magic [4]byte
		_, err = io.ReadFull(f, magic[:])
		f.Close()
		if err != nil || string(magic[:2]) != "#!" {
			return r, fail("installer_format", "This command expects a legacy script. For a verified ELF package, stop Milvus and run the package with a new destination filename.")
		}
		bin, err := a.binPath()
		if err != nil {
			return r, err
		}
		flags := []string{"bash", file}
		if jsonMode {
			flags = append(flags, "--json")
		}
		if err := os.Setenv("MILVUS_LOCAL_HOME", a.root); err != nil {
			return r, err
		}
		if err := os.Setenv("MILVUS_LOCAL_BIN_DIR", filepath.Dir(bin)); err != nil {
			return r, err
		}
		return r, syscall.Exec("/bin/bash", flags, os.Environ())
	}
	control, err := lock(filepath.Join(a.root, "control.lock"), false)
	if err != nil {
		return r, err
	}
	defer control.Close()
	if active, err := os.Readlink(filepath.Join(a.root, "current")); err != nil || active != a.release {
		return r, fail("changed", "Installation changed, retry with the current milvus command")
	}
	if transfer {
		return a.transfer(action, args)
	}
	switch action {
	case "version", "--version", "-v":
		r.Status = "version"
		return r, nil
	case "logs":
		r.Status = "logs"
		r.Message, err = a.recentLogs()
		return r, err
	case "stop", "uninstall":
		if err = a.stop(); err != nil {
			return r, err
		}
		if action == "stop" {
			r.Status = "stopped"
			return r, nil
		}
		if action == "uninstall" {
			if err = a.uninstall(); err != nil {
				return r, err
			}
			r.Status = "uninstalled"
			r.Message = "Kept data at " + a.data
			return r, nil
		}
	case "update":
		r.Status = "current"
		r.Message = "Pinned local release. To upgrade, stop Milvus and extract a trusted package to a new filename. Keep the previous executable for rollback."
		return r, nil
	case "status", "start", "restart":
	default:
		return r, fail("usage", usage)
	}
	p, err := a.owner()
	if err != nil {
		return r, err
	}
	if p != nil && action == "start" && configFile != "" {
		return r, fail("already_running", "Use milvus restart --config FILE to change a running server")
	}
	if p == nil && action == "status" {
		r.Status = "stopped"
		return r, nil
	}
	if p == nil || action == "restart" {
		// Load and validate exactly the bytes we will start with before stopping a live service.
		cfg, e := a.launchSettings(configFile)
		if e != nil {
			return r, e
		}
		r.Warnings = cfg.warnings
		if p != nil {
			if e = cfg.preflight(p); e != nil {
				return r, e
			}
		}
		if e = a.stageConfig(cfg); e != nil {
			return r, e
		}
		if p != nil {
			if e = a.stop(); e != nil {
				os.RemoveAll(cfg.dir)
				return r, e
			}
		}
		if p, err = a.start(cfg); err != nil {
			os.RemoveAll(cfg.dir)
			return r, err
		}
	}
	r.PID = p.PID
	r.URI = address(p.Port)
	r.Status = "running"
	if action == "status" {
		r.Ready = p.probe(!p.Ready) == nil
		return r, nil
	}
	err = a.wait(p)
	r.Ready = err == nil
	return r, err
}

func (a install) binPath() (string, error) {
	b, e := os.ReadFile(filepath.Join(a.root, "bin-path"))
	if e != nil {
		return "", e
	}
	path := strings.TrimSuffix(string(b), "\n")
	if !filepath.IsAbs(path) || filepath.Base(path) != "milvus" {
		return "", fail("bad_link", "Invalid command path")
	}
	return path, nil
}
func (a install) uninstall() error {
	// The portable launcher is owned by its caller and has no installed link.
	portable := bareInstall != nil && strings.HasPrefix(filepath.Base(a.release), "portable-")
	var bin string
	if !portable {
		path, e := a.binPath()
		if e != nil {
			return e
		}
		if target, e := os.Readlink(path); e != nil || target != filepath.Join(a.root, "current", "milvus") {
			return fail("bad_link", "Refusing to remove unrelated command %s", path)
		}
		bin = path
	}
	// Only unlink the pinned tool. Do not recursively remove a user cache.
	home, e := os.OpenRoot(a.root)
	if e != nil {
		return e
	}
	defer home.Close()
	tool := filepath.Join("tools", backupToolName, backupToolVersion, backupToolName)
	if e = home.Remove(tool); e != nil && !errors.Is(e, os.ErrNotExist) {
		return e
	}
	if !portable {
		if e := os.Remove(bin); e != nil {
			return e
		}
	}
	if e := os.Remove(filepath.Join(a.root, "current")); e != nil {
		return e
	}
	if portable {
		// Keep user data and the verified offline language cache for reinstall.
		return os.RemoveAll(a.release)
	}
	// Never delete the installation root or recursively follow symlinks to data.
	entries, e := os.ReadDir(filepath.Join(a.root, "releases"))
	if e != nil {
		return e
	}
	for _, entry := range entries {
		dir := filepath.Join(a.root, "releases", entry.Name())
		if entry.IsDir() && marker(dir) && strings.HasPrefix(entry.Name(), "0.") {
			if e := os.RemoveAll(dir); e != nil {
				return e
			}
		}
	}
	return nil
}

func main() {
	syscall.Umask(0077)
	var args []string
	jsonMode := false
	for _, arg := range os.Args[1:] {
		if arg == "--json" {
			jsonMode = true
		} else {
			args = append(args, arg)
		}
	}
	if help := helpText(args); help != "" {
		if jsonMode {
			_ = json.NewEncoder(os.Stdout).Encode(reply{
				Status: "help", Message: help, Version: version, LocalVersion: edition, Platform: platform,
			})
		} else {
			fmt.Fprintln(os.Stdout, help)
		}
		return
	}
	a, err := locate()
	var r reply
	if err == nil {
		r, err = a.command(args, jsonMode)
		if jsonMode && r.Status != "uninstalled" {
			r.CLI = a.cliPath()
		}
	}
	r.Version = version
	r.LocalVersion = edition
	r.Platform = platform
	exit := 0
	if err != nil {
		r.Status = "error"
		r.Code = "system"
		r.Message = err.Error()

		exit = 1
		var p *problem
		if errors.As(err, &p) {
			r.Code = p.Code
			if p.Code == "usage" {
				exit = 2
			}
		}
	}
	if !jsonMode {
		for _, warning := range r.Warnings {
			fmt.Fprintln(os.Stderr, "Warning:", warning)
		}
	}
	switch {
	case jsonMode:
		_ = json.NewEncoder(os.Stdout).Encode(r)
	case err != nil:
		fmt.Fprintf(os.Stderr, "Milvus Local [%s] %s\n", r.Code, r.Message)
		if r.Stage != "" {
			fmt.Fprintln(os.Stderr, "Target staging prefix", r.Stage)
		}
		if r.Log != "" {
			fmt.Fprintln(os.Stderr, "Log", r.Log)
		}
	case r.Status == "version":
		fmt.Fprintf(os.Stdout, "Milvus Local  v%s\nMilvus Core   v%s\nPlatform      %s\n", edition, version, platform)
	case r.Status == "follow":
		// Already streamed to stdout.
	case r.Config != nil:
		if err := printConfig(r.Config); err != nil {
			fmt.Fprintln(os.Stderr, err)
			exit = 1
		}
	case r.Status == "logs" || r.Status == "configured" || r.Status == "valid":
		fmt.Fprintln(os.Stdout, r.Message)
	default:
		fmt.Fprintf(os.Stdout, "Milvus Local v%s   Milvus Core v%s   %s\n", edition, version, r.Status)
		if r.PID != 0 {
			fmt.Fprintf(os.Stdout, "Endpoint  %s\nPID       %d\nReady     %s\nData      %s\n", r.URI, r.PID, strconv.FormatBool(r.Ready), a.data)
			fmt.Fprintln(os.Stdout, "Run 'milvus stop' to stop the server.")
		}
		if r.Stage != "" {
			fmt.Fprintln(os.Stdout, "Target staging prefix", r.Stage)
		}
		if r.Message != "" {
			fmt.Fprintln(os.Stdout, r.Message)
		}
	}
	os.Exit(exit)
}
