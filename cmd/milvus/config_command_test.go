package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"net"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
)

func configFixture(t *testing.T) install {
	t.Helper()
	a := fixture(t)
	if err := os.Symlink(a.release, filepath.Join(a.root, "current")); err != nil {
		t.Fatal(err)
	}
	return a
}
func runConfig(t *testing.T, a install, args ...string) reply {
	t.Helper()
	r, err := a.command(append([]string{"config"}, args...), true)
	if err != nil {
		t.Fatalf("%v: %v", args, err)
	}
	return r
}
func putYAML(t *testing.T, path, body string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(body), 0600); err != nil {
		t.Fatal(err)
	}
}
func readYAML(t *testing.T, path string) string {
	t.Helper()
	b, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(b)
}

func TestConfigLifecycle(t *testing.T) {
	a := configFixture(t)
	path := a.configPath()
	if r := runConfig(t, a, "show"); r.Config["proxy.port"] != 19530 || r.Config["log.level"] != "warn" || r.ConfigFile != path {
		t.Fatal(r)
	}
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("show created a file")
	}
	putYAML(t, path, "# keep this comment\nproxy:\n  maxDimension: 64\nlog.level: info\n")
	runConfig(t, a, "set", "proxy.port", "29530")
	runConfig(t, a, "set", "log.level", "debug")
	runConfig(t, a, "validate")
	r := runConfig(t, a, "show")
	if r.Config["log.level"] != "debug" || r.Config["proxy.port"] != 29530 || r.Config["proxy.maxDimension"] != 64 {
		t.Fatal(r)
	}
	saved := readYAML(t, path)
	if !strings.Contains(saved, "# keep this comment") {
		t.Fatal("lost comments")
	}
	for _, args := range [][]string{
		{"set", "proxy.port", "70000"}, {"set", "log.level", "verbose"}, {"set", "mq.type", "pulsar"},
		{"set", "proxy.port", "invalid"}, {"set", "proxy.maxDimension", "0"}, {"set", "proxy", "true"},
		{"set", "proxy.port", "12\n---\n23"}, {"set", "proxy.port.nested", "42"},
		{"set", "common.security.tlsMode", "1"}, {"set", "minio.rootPath", "other"},
		{"edit", "extra"}, {"reset", "unexpected"}, {"show", "--active"},
	} {
		if _, err := a.configCommand(args); err == nil {
			t.Errorf("accepted %v", args)
		}
		if saved != readYAML(t, path) {
			t.Fatal("failed edit changed file")
		}
	}
	r = runConfig(t, a, "reset")
	if saved != readYAML(t, r.ConfigBackup) {
		t.Fatal("lost backup")
	}
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatal(err)
	}
	if runConfig(t, a, "show").Config["proxy.port"] != 19530 {
		t.Fatal("reset ignored")
	}
	if _, err := os.Stat(filepath.Join(a.data, "instance.json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("config commands initialized the database")
	}
	for _, file := range []string{r.ConfigBackup, path} {
		if file == path {
			runConfig(t, a, "set", "log.level", "info")
		}
		if st, err := os.Stat(file); err != nil || st.Mode().Perm() != 0600 {
			t.Fatal("expected private YAML", file, err)
		}
	}
}

func TestUserConfigLayering(t *testing.T) {
	a := configFixture(t)
	legacy := filepath.Join(a.release, "configs/user.yaml")
	putYAML(t, legacy, "proxy:\n  maxFieldNum: 32\n  maxDimension: 16\n")
	putYAML(t, a.configPath(), "proxy.maxDimension: 64\nlog:\n  level: debug\n")
	external := filepath.Join(a.root, "alt.yaml")
	raw := "proxy:\n  port: 39530\n  maxDimension: 128\nmq:\n  type: pulsar\n"
	putYAML(t, external, raw)
	r := runConfig(t, a, "show", "--config="+external)
	if r.Config["proxy.port"] != 39530 || r.Config["proxy.maxFieldNum"] != 32 || r.Config["proxy.maxDimension"] != 128 || r.Config["log.level"] != "warn" || len(r.Warnings) == 0 || r.Config["mq.type"] != nil {
		t.Fatal(r)
	}
	cfg, err := a.launchSettings(external)
	if err != nil {
		t.Fatal(err)
	}
	if err = a.stageConfig(cfg); err != nil {
		t.Fatal(err)
	}
	putYAML(t, external, "log: {level: error}\n")
	if readYAML(t, filepath.Join(cfg.dir, "user.yaml")) != raw || readYAML(t, filepath.Join(cfg.dir, "default.yaml")) != readYAML(t, legacy) {
		t.Fatal("staged config changed")
	}
	if st, err := os.Stat(cfg.dir); err != nil || st.Mode().Perm() != 0700 {
		t.Fatal(err)
	}
	if r = runConfig(t, a, "show"); r.Config["proxy.maxDimension"] != 64 || r.Config["log.level"] != "debug" {
		t.Fatal(r)
	}
	t.Setenv("MILVUS_LOCAL_PORT", "29530")
	if r = runConfig(t, a, "show"); r.Config["proxy.port"] != 29530 {
		t.Fatal(r)
	}
	t.Setenv("MILVUS_LOCAL_PORT", "")
	putYAML(t, external, "proxy.port: 39530\n")
	if r = runConfig(t, a, "show", "--config", external); r.Config["proxy.port"] != 39530 {
		t.Fatal(r)
	}
	if readYAML(t, filepath.Join(a.release, "configs/milvus.yaml")) != "{}\n" {
		t.Fatal("modified original template")
	}
}

func TestValidateRejectsInvalidOrAmbiguousInput(t *testing.T) {
	a := configFixture(t)
	for _, s := range []string{
		"[a,b]", "proxy: [", "proxy.port: 80\nproxy.port: 90",
		"proxy: {port: 80}\nproxy.port: 90", "log: {level: warn}\n---\nlog: {level: info}",
		"proxy.http.enabled: false", "proxy.http.port: 23456", "common.security.authorizationEnabled: invalid",
		"etcd.rootPath: new", "etcd.ssl.enabled: true", "minio.useSSL: true", "proxy.port: 0",
	} {
		putYAML(t, a.configPath(), s)
		if _, err := a.configCommand([]string{"validate"}); err == nil {
			t.Errorf("accepted %q", s)
		}
	}
	path := filepath.Join(a.root, "alt.yaml")
	if _, err := a.command([]string{"restart", "--config", path}, true); err == nil {
		t.Fatal("accepted missing config")
	}
	if err := os.Symlink(a.configPath(), path); err != nil {
		t.Fatal(err)
	}
	if _, err := readConfig(path, true); err == nil {
		t.Fatal("accepted symlink")
	}
	for _, args := range [][]string{{"start", "--config"}, {"--config="}, {"restart", "bad"}, {"stop", "--config", path}} {
		if _, err := a.command(args, true); err == nil {
			t.Fatal(args)
		}
	}
}

func TestConfigDisplayRedactsCredentials(t *testing.T) {
	a := configFixture(t)
	putYAML(t, a.configPath(), "common.security.defaultRootPassword: do-not-print\ntrace.otlp.headers: do-not-print\npulsar.authParams: do-not-print\ncustom:\n  remote: https://u:do-not-print@host\n  providers:\n    - api_key: do-not-print\n      model: pg\ncredential:\n  example:\n    private_key: do-not-print\n")
	raw, err := json.Marshal(runConfig(t, a, "show"))
	if err != nil || bytes.Contains(raw, []byte("do-not-print")) || !bytes.Contains(raw, []byte("[redacted]")) || !bytes.Contains(raw, []byte("pg")) {
		t.Fatal("redaction failed", err)
	}
}

func TestConfigEditorAndConcurrentChange(t *testing.T) {
	a := configFixture(t)
	path := a.configPath()
	putYAML(t, path, "log.level: warn\n")
	script := filepath.Join(a.root, "edit")
	t.Setenv("VISUAL", "")
	t.Setenv("EDITOR", script)
	edit := func(contents string) {
		putYAML(t, script, "#!/bin/sh\nset -eu\n"+contents+"\n")
		if err := os.Chmod(script, 0700); err != nil {
			t.Fatal(err)
		}
	}
	edit("echo 'log.level: info' > \"$1\"")
	runConfig(t, a, "edit")
	for _, body := range []string{"exit 1", "echo 'proxy: [' > \"$1\""} {
		edit(body)
		if _, err := a.configCommand([]string{"edit"}); err == nil {
			t.Fatal("accepted failed edit")
		}
		if readYAML(t, path) != "log.level: info\n" {
			t.Fatal("bad edit replaced profile")
		}
	}
	t.Setenv("TEST_PROFILE", path)
	edit("echo 'log.level: error' > \"$TEST_PROFILE\"")
	if _, err := a.configCommand([]string{"edit"}); err == nil {
		t.Fatal("lost concurrent update")
	}
	if readYAML(t, path) != "log.level: error\n" {
		t.Fatal("overwrote concurrent update")
	}
}

func TestConfigPortPreflight(t *testing.T) {
	a := configFixture(t)
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	port := ln.Addr().(*net.TCPAddr).Port
	putYAML(t, a.configPath(), "proxy.port: "+strconv.Itoa(port))
	cfg, err := a.launchSettings("")
	if err != nil {
		t.Fatal(err)
	}
	if cfg.preflight(&process{Port: port}) != nil || cfg.preflight(&process{Port: 1}) == nil {
		t.Fatal("bad port preflight")
	}
	t.Setenv("MILVUS_LOCAL_PORT", "auto")
	if _, _, _, err := a.prepare(); err != nil {
		t.Fatal(err)
	}
	c, err := a.loadInstance()
	if err != nil {
		t.Fatal(err)
	}
	putYAML(t, a.configPath(), "proxy.port: "+strconv.Itoa(c.S3))
	t.Setenv("MILVUS_LOCAL_PORT", "")
	if _, err := a.launchSettings(""); err == nil {
		t.Fatal("accepted reserved object store port")
	}
	t.Setenv("MILVUS_LOCAL_PORT", "auto")
	fresh, _, _, err := a.prepare()
	if err != nil || fresh.internalPort(fresh.Port) {
		t.Fatal("auto conflict", err)
	}
}
