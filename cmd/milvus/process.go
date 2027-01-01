package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

func validSnapshot(name string) bool {
	return strings.HasPrefix(name, ".config-") && filepath.Base(name) == name
}

type process struct {
	ConfigDir   string `json:"config_dir,omitempty"`
	ConfigFile  string `json:"config_file,omitempty"`
	LogLevel    string `json:"log_level,omitempty"`
	RequireAuth bool   `json:"require_auth,omitempty"`
	Ready       bool   `json:"ready"`
	PID         int    `json:"pid"`
	Born        string `json:"start_ticks"`
	Token       string `json:"token"`
	Port        int    `json:"port"`
	Metrics     int    `json:"metrics_port"`
}

func proc(pid int, file string) string { return "/proc/" + strconv.Itoa(pid) + "/" + file }
func startTicks(pid int) (string, error) {
	b, err := os.ReadFile(proc(pid, "stat"))
	if err != nil {
		return "", err
	}
	// Field 2 (comm) can contain whitespace and parentheses. Field 22 is starttime.
	fields := strings.Fields(string(b[bytes.LastIndexByte(b, ')')+1:]))
	if len(fields) < 20 {
		return "", fail("proc", "Cannot parse process status")
	}
	if fields[0] == "Z" || fields[0] == "X" {
		return "", os.ErrNotExist
	}
	return fields[19], nil
}
func (p process) matches() bool {
	ticks, e := startTicks(p.PID)
	if e != nil || ticks != p.Born || len(p.Token) != 32 {
		return false
	}
	b, e := os.ReadFile(proc(p.PID, "environ"))
	return e == nil && bytes.Contains(b, []byte("\x00MILVUS_LOCAL_OWNER="+p.Token+"\x00"))
}
func (a install) owner() (*process, error) {
	// This lock is inherited by the engine and automatically released on crash.
	f, e := lock(filepath.Join(a.run, "live.lock"), true)
	if e == nil {
		f.Close()
		return nil, nil
	}
	if !errors.Is(e, syscall.EWOULDBLOCK) {
		return nil, e
	}
	var p process
	raw, err := os.ReadFile(filepath.Join(a.run, "process.json"))
	if err != nil || json.Unmarshal(raw, &p) != nil || p.PID <= 1 || !p.matches() {
		// A dying process can lose its /proc identity before Linux releases the
		// final file descriptor. Only an acquired lock proves it is safe to reuse.
		for attempt := 0; attempt < 50; attempt++ {
			time.Sleep(20 * time.Millisecond)
			lockFile, e := lock(filepath.Join(a.run, "live.lock"), true)
			if e == nil {
				lockFile.Close()
				return nil, nil
			}
			if !errors.Is(e, syscall.EWOULDBLOCK) {
				return nil, e
			}
		}
		return nil, fail("owner_unknown", "Live lock is held but process identity cannot be verified. Refusing to signal or replace it.")
	}
	return &p, nil
}

// The compact loader runs from a sealed descriptor. A restricted environment
// can reject it even when the launcher itself is executable. Make this distinct
// from transient process limits and ordinary failures of the multi-file build.
const sealedLoaderPath = "/proc/self/fd/5"

func loaderFailure(err error) error {
	if errors.Is(err, syscall.EPERM) || errors.Is(err, syscall.EACCES) ||
		errors.Is(err, syscall.ENOSYS) || errors.Is(err, syscall.ENOENT) {
		return fail("loader_unavailable", "The compact build needs Linux memfd and permission to execute its sealed loader via /proc/self/fd. Check the runtime and directory permissions or use the multi-file build. The system reported %v", err)
	}
	return err
}

func (a install) start(cfg *launchConfig) (*process, error) {
	f, e := lock(filepath.Join(a.run, "live.lock"), true)
	if e != nil {
		return nil, e
	}
	defer f.Close()
	instance, env, metrics, e := a.prepareConfig(cfg)
	if e != nil {
		return nil, e
	}
	if info, e := os.Stat(a.log); e == nil && info.Size() > 16<<20 {
		if e = os.Rename(a.log, a.log+".1"); e != nil {
			return nil, e
		}
	}
	log, e := os.OpenFile(a.log, os.O_CREATE|os.O_APPEND|os.O_WRONLY|syscall.O_NOFOLLOW, 0600)
	if e != nil {
		return nil, e
	}
	defer log.Close()
	p := &process{ConfigDir: filepath.Base(cfg.dir), ConfigFile: cfg.path, LogLevel: cfg.level, RequireAuth: instance.RequireAuth, Token: nonce(16), Port: instance.Port, Metrics: metrics}
	cmd, cleanup, e := a.engineCommand(f)
	if e != nil {
		return nil, e
	}
	defer cleanup()
	cmd.Dir = a.data
	cmd.Env = append(env, "MILVUS_LOCAL_OWNER="+p.Token)
	cmd.Stdout = log
	cmd.Stderr = log
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	if e = cmd.Start(); e != nil {
		if cmd.Path == sealedLoaderPath {
			e = loaderFailure(e)
		}
		return nil, e
	}
	p.PID = cmd.Process.Pid
	p.Born, e = startTicks(p.PID)
	if e == nil {
		e = writeJSON(filepath.Join(a.run, "process.json"), p)
	}
	if e != nil {
		_ = cmd.Process.Signal(syscall.SIGTERM)
		_ = cmd.Wait()
		return nil, e
	}
	go func() { _ = cmd.Wait() }()
	return p, nil
}

func (a install) stop() error {
	p, e := a.owner()
	if e != nil || p == nil {
		return e
	}
	// On modern Linux os.FindProcess retains a pidfd. Recheck the instance
	// token and process start time after obtaining the handle.
	h, e := os.FindProcess(p.PID)
	if e != nil {
		return e
	}
	defer h.Release()
	if !p.matches() {
		return fail("owner_changed", "Process changed during shutdown")
	}
	if e = h.Signal(syscall.SIGTERM); e != nil && !errors.Is(e, os.ErrProcessDone) {
		return e
	}
	deadline := time.Now().Add(90 * time.Second)
	for time.Now().Before(deadline) {
		f, err := lock(filepath.Join(a.run, "live.lock"), true)
		if err == nil {
			f.Close()
			_ = os.Remove(filepath.Join(a.run, "process.json"))
			if validSnapshot(p.ConfigDir) {
				return os.RemoveAll(filepath.Join(a.run, p.ConfigDir))
			}
			return nil
		}
		if !errors.Is(err, syscall.EWOULDBLOCK) {
			return err
		}
		time.Sleep(50 * time.Millisecond)
	}
	return fail("stop_timeout", "Graceful shutdown is still pending. No forced termination was sent.")
}

var httpClient = &http.Client{
	Timeout:       2 * time.Second,
	Transport:     &http.Transport{Proxy: nil, DisableKeepAlives: true},
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
}

func (p process) post(route string, body any) (json.RawMessage, int, error) {
	b, e := json.Marshal(body)
	if e != nil {
		return nil, 0, e
	}
	r, e := httpClient.Post(address(p.Port)+"/v2/vectordb/"+route, "application/json", bytes.NewReader(b))
	if e != nil {
		return nil, 0, e
	}
	defer r.Body.Close()
	var obj struct {
		Code *int            `json:"code"`
		Data json.RawMessage `json:"data"`
	}
	if json.NewDecoder(io.LimitReader(r.Body, 4<<20)).Decode(&obj) != nil || obj.Code == nil {
		return nil, 0, fail("not_ready", "Invalid %s response", route)
	}
	if r.StatusCode == http.StatusUnauthorized && *obj.Code == 1800 && route == "collections/list" {
		return nil, 1800, fail("authentication_required", "Authentication required")
	}
	if r.StatusCode != http.StatusOK || *obj.Code == 1800 {
		return nil, 0, fail("not_ready", "Invalid %s response", route)
	}
	if *obj.Code != 0 {
		return nil, *obj.Code, fail("not_ready", "%s returned %d", route, *obj.Code)
	}
	return obj.Data, 0, nil
}
func (p process) probe(recovering bool) error {
	res, e := httpClient.Get(address(p.Metrics) + "/healthz")
	if e != nil {
		return e
	}
	b, e := io.ReadAll(io.LimitReader(res.Body, 64))
	res.Body.Close()
	if e != nil || res.StatusCode != 200 || strings.TrimSpace(string(b)) != "OK" {
		return fail("not_ready", "Health check pending")
	}
	// Only the exact native anonymous denial, after healthz on the
	// instance's private metrics port, proves a protected proxy is live.
	// Do not store, print or guess credentials for a readiness check.
	names, code, e := p.post("collections/list", struct{}{})
	if code == 1800 {
		return nil
	}
	if e != nil {
		return e
	}
	enabled, _, err := requestedAuth()
	if err != nil {
		return err
	}
	if p.RequireAuth || enabled {
		return fail("auth_mismatch", "Anonymous requests are accepted. Restart with authorization enabled")
	}
	var collections []string
	if json.Unmarshal(names, &collections) != nil {
		return fail("not_ready", "Invalid list response")
	}
	if recovering {
		for _, name := range collections {
			// A restored Proxy can accept list calls before its QueryNode is ready.
			// Never implicitly load a collection the user explicitly released.
			_, code, err := p.post("entities/query", map[string]any{"collectionName": name, "filter": "", "outputFields": []string{"count(*)"}, "consistencyLevel": "Strong"})
			if err != nil && code != 101 {
				return err
			}
		}
	}
	return nil
}
func (a install) wait(p *process) error {
	start := time.Now()
	var err error
	for time.Since(start) < 90*time.Second {
		if !p.matches() {
			return fail("engine_exit", "Milvus exited before becoming ready. Inspect %s", a.log)
		}
		if err = p.probe(!p.Ready); err == nil {
			owner, e := a.owner()
			if e != nil {
				return e
			}
			if owner == nil || owner.PID != p.PID {
				return fail("lost_lock", "Engine lost its process lock")
			}
			// Cache only the initial recovery barrier, tied to this process identity.
			// Later invocations still check health and the real SDK endpoint.
			if !p.Ready {
				p.Ready = true
				return writeJSON(filepath.Join(a.run, "process.json"), p)
			}
			return nil
		}
		var detail *problem
		if errors.As(err, &detail) && (detail.Code == "auth_mismatch" || detail.Code == "invalid_auth") {
			return err
		}
		time.Sleep(25 * time.Millisecond)
	}
	return fail("startup_timeout", "Service is still not ready (%v). Inspect logs or use milvus stop", err)
}
