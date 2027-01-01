package main

import (
	"bytes"
	"context"
	"errors"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestRecentLogs(t *testing.T) {
	a := install{log: filepath.Join(t.TempDir(), "milvus.log")}
	if _, err := a.recentLogs(); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("missing log: %v", err)
	}
	tail := strings.Repeat("retained\n", 79) + "last"
	for _, suffix := range []string{"", "\n"} {
		if err := os.WriteFile(a.log, []byte("dropped\n"+tail+suffix), 0600); err != nil {
			t.Fatal(err)
		}
		got, err := a.recentLogs()
		if err != nil || got != tail {
			t.Fatalf("wrong tail %q, %v", got, err)
		}
	}
}

func TestLogCursor(t *testing.T) {
	path := filepath.Join(t.TempDir(), "milvus.log")
	var c logCursor
	defer c.close()
	poll := func(want string) {
		t.Helper()
		var out bytes.Buffer
		if err := c.poll(path, &out); err != nil || out.String() != want {
			t.Fatalf("got %q, %v; want %q", out.String(), err, want)
		}
	}
	write := func(data string, flags int) {
		t.Helper()
		f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|flags, 0600)
		if err != nil {
			t.Fatal(err)
		}
		defer f.Close()
		if _, err := f.WriteString(data); err != nil {
			t.Fatal(err)
		}
	}

	poll("") // Not started yet.
	tail := strings.Repeat("kept\n", 79) + "partial"
	write("old\n"+tail, os.O_APPEND)
	poll(tail)
	write(" line\n", os.O_APPEND)
	poll(" line\n")
	poll("")
	write("truncated\n", os.O_TRUNC)
	poll("truncated\n")
	write("rewritten and larger\n", os.O_TRUNC)
	poll("rewritten and larger\n")
	write("last line\n", os.O_APPEND)
	if err := os.Rename(path, path+".1"); err != nil {
		t.Fatal(err)
	}
	poll("last line\n")
	poll("")
	next := strings.Repeat("rotated\n", 90)
	write(next, os.O_APPEND)
	poll(next)
	poll("")
}

func TestLogCursorRejectsReplacedSymlink(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "milvus.log")
	if err := os.WriteFile(path, nil, 0600); err != nil {
		t.Fatal(err)
	}
	var c logCursor
	defer c.close()
	if err := c.poll(path, io.Discard); err != nil {
		t.Fatal(err)
	}
	if err := os.Rename(path, path+".1"); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(path+".1", path); err != nil {
		t.Fatal(err)
	}
	if err := c.poll(path, io.Discard); err == nil {
		t.Fatal("followed a symlink")
	}
}

func TestFollowRejectsJSON(t *testing.T) {
	// Using a directory also prevents accidental follow if dispatch regresses.
	a := install{log: t.TempDir(), root: t.TempDir()}
	for _, flag := range []string{"-f", "--follow"} {
		_, err := a.command([]string{"logs", flag}, true)
		var p *problem
		if !errors.As(err, &p) || p.Code != "usage" {
			t.Fatalf("logs %s --json: %v", flag, err)
		}
	}
}

// Keep the process-wide signal handler and stdout streaming in a child.
func TestFollowLogsInterrupt(t *testing.T) {
	const child = "MILVUS_TEST_LOG_FOLLOW_HOME"
	if root := os.Getenv(child); root != "" {
		a := installAt(root, "")
		if _, err := a.command([]string{"logs", "--follow"}, false); err != nil {
			t.Fatal(err)
		}
		return
	}
	root := t.TempDir()
	if err := os.Mkdir(filepath.Join(root, "logs"), 0700); err != nil {
		t.Fatal(err)
	}
	const initial = "ready\n"
	if err := os.WriteFile(installAt(root, "").log, []byte(initial), 0600); err != nil {
		t.Fatal(err)
	}
	// Holding this lock must not prevent a read-only follower from attaching.
	control, err := lock(filepath.Join(root, "control.lock"), false)
	if err != nil {
		t.Fatal(err)
	}
	defer control.Close()
	ctx, cancel := context.WithTimeout(t.Context(), 10*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, os.Args[0], "-test.run=^TestFollowLogsInterrupt$")
	cmd.Env = append(os.Environ(), child+"="+root)
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := cmd.Start(); err != nil {
		t.Fatal(err)
	}
	buf := make([]byte, len(initial))
	if _, err := io.ReadFull(pipe, buf); err != nil || string(buf) != initial {
		cancel()
		cmd.Wait()
		t.Fatalf("did not stream initial logs: %q, %v", buf, err)
	}
	if err := cmd.Process.Signal(os.Interrupt); err != nil {
		cancel()
		cmd.Wait()
		t.Fatal(err)
	}
	if err := cmd.Wait(); err != nil {
		t.Fatalf("Ctrl-C: %v", err)
	}
}
