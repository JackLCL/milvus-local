package main

import (
	"errors"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

func TestHelpForAgents(t *testing.T) {
	for _, flag := range []string{"--help", "help", "-h"} {
		text := helpText([]string{flag})
		for _, want := range []string{"milvus --json", "milvus status --json", "milvus stop", "config --help"} {
			if !strings.Contains(text, want) {
				t.Fatal("missing", want)
			}
		}
	}
	for _, args := range [][]string{nil, {"stop"}, {"config", "show"}, {"logs", "-f"}} {
		if helpText(args) != "" {
			t.Fatal("changed command interpretation", args)
		}
	}
}

func TestLifecycleCommands(t *testing.T) {
	a := configFixture(t)
	for _, name := range []string{"up", "down", "backup", "restore", "migrate"} {
		for _, args := range [][]string{{name}, {name, "-h"}, {name, "--help"}, {"help", name}} {
			if helpText(args) != "" {
				t.Fatalf("unexpected help for %v", args)
			}
			_, err := a.command(args, true)
			var p *problem
			if !errors.As(err, &p) || p.Code != "usage" {
				t.Fatalf("%v returned %v, want usage error", args, err)
			}
		}
	}

	overview := helpText([]string{"--help"})
	if regexp.MustCompile(`\b(backup|restore|migrate)\b`).MatchString(overview) {
		t.Fatal("unexpected data transfer commands in help", overview)
	}
	if !strings.HasPrefix(overview, "milvus [--config FILE] [--json]\n") {
		t.Fatal("expected the default invocation first", overview)
	}
	for _, op := range []string{"start", "status", "stop", "restart", "update"} {
		text := helpText([]string{op, "--help"})
		line, _, _ := strings.Cut(text, "\n")
		if line == "" || !strings.Contains(overview, line+"\n") || text != helpText([]string{"help", op}) {
			t.Fatalf("inconsistent help for %s: %q", op, text)
		}
	}
	aliases := regexp.MustCompile(`\bmilvus (start|up|down)\b`)
	if match := aliases.FindString(overview + "\n" + configHelp); match != "" {
		t.Fatalf("unexpected alias in help: %s", match)
	}
}

func TestManualUpdateGuidance(t *testing.T) {
	a := configFixture(t)
	help := helpText([]string{"update", "-h"})
	if strings.Contains(usage+help, "local.run") || !strings.Contains(help, "milvus update [--json]") {
		t.Fatalf("unexpected update usage: %q", help)
	}
	for _, jsonMode := range []bool{false, true} {
		r, err := a.command([]string{"update"}, jsonMode)
		if err != nil || r.Status != "current" || !strings.Contains(help, r.Message) ||
			!strings.Contains(r.Message, "manual") || !strings.Contains(r.Message, "/docs/upgrade.md") {
			t.Fatalf("unexpected update guidance: %+v, %v", r, err)
		}
	}
}

func TestCLIPath(t *testing.T) {
	root := t.TempDir()
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	link := filepath.Join(root, "milvus")
	app := install{root: root}
	if app.cliPath() != exe {
		t.Fatal("portable path")
	}
	if err := os.WriteFile(filepath.Join(root, "bin-path"), []byte(link+"\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if app.cliPath() != exe {
		t.Fatal("reported missing link")
	}
	if err := os.WriteFile(link, []byte("not this executable"), 0700); err != nil {
		t.Fatal(err)
	}
	if app.cliPath() != exe {
		t.Fatal("reported stale link")
	}
	if err := os.Remove(link); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(exe, link); err != nil {
		t.Fatal(err)
	}
	if app.cliPath() != link {
		t.Fatal("expected installed path")
	}
}

func TestOptInPortRecovery(t *testing.T) {
	a := fixture(t)
	l, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	busy := l.Addr().(*net.TCPAddr).Port
	setting := strconv.Itoa(busy)
	t.Setenv("MILVUS_LOCAL_PORT", setting)
	var p *problem
	if _, _, _, err := a.prepare(); !errors.As(err, &p) || p.Code != "port_unavailable" || !strings.Contains(p.Error(), "MILVUS_LOCAL_PORT=auto '"+a.cliPath()+"'") {
		t.Fatalf("fixed port conflict: %v", err)
	}
	cfg := &launchConfig{path: "/tmp/Joe's test.yaml"}
	if got := a.portRetry(cfg); !strings.HasSuffix(got, ` --config '/tmp/Joe'\''s test.yaml'`) {
		t.Fatalf("missing quoted config override: %s", got)
	}
	if _, err := os.Stat(filepath.Join(a.data, "instance.json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("unexpected metadata after conflict", err)
	}
	// Set a busy persisted SDK port on an otherwise valid instance.
	t.Setenv("MILVUS_LOCAL_PORT", "auto")
	initial, _, _, err := a.prepare()
	if err != nil {
		t.Fatal(err)
	}
	initial.Port = busy
	if err := writeJSON(filepath.Join(a.data, "instance.json"), initial); err != nil {
		t.Fatal(err)
	}
	got, _, _, err := a.prepare()
	if err != nil {
		t.Fatal(err)
	}
	if !validPort(got.Port) || got.Port == busy {
		t.Fatal("did not select a free port")
	}
	initial.Port = got.Port
	if got != initial {
		t.Fatal("changed fields other than the SDK listener")
	}
	t.Setenv("MILVUS_LOCAL_PORT", "")
	if saved, err := a.loadInstance(); err != nil || saved != got {
		t.Fatal("selected port did not persist", err)
	}
	t.Setenv("MILVUS_LOCAL_PORT", "0")
	if _, err := a.loadInstance(); err == nil {
		t.Fatal("accepted zero port")
	}
}
