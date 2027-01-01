package main

import (
	"encoding/json"
	"errors"
	"net"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"testing"
)

func fixture(t *testing.T) install {
	t.Helper()
	root := t.TempDir()
	a := installAt(root, filepath.Join(root, "releases/0.test"))
	for _, d := range []string{a.data, filepath.Join(a.release, "configs"), a.run} {
		if err := os.MkdirAll(d, 0700); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(a.release, "configs", "milvus.yaml"), []byte("{}\n"), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("MILVUS_LOCAL_PORT", "")
	return a
}

func TestRequireMainConfigBeforeInstanceWrites(t *testing.T) {
	a := fixture(t)
	path := filepath.Join(a.release, "configs", "milvus.yaml")
	for _, invalid := range []string{"empty", "directory", "missing"} {
		if err := os.Remove(path); err != nil {
			t.Fatal(err)
		}
		switch invalid {
		case "empty":
			if err := os.WriteFile(path, nil, 0600); err != nil {
				t.Fatal(err)
			}
		case "directory":
			if err := os.Mkdir(path, 0700); err != nil {
				t.Fatal(err)
			}
		}
		var p *problem
		if _, _, _, err := a.prepare(); !errors.As(err, &p) || p.Code != "invalid_install" {
			t.Fatalf("accepted %s config, error %v", invalid, err)
		}
		if files, err := os.ReadDir(a.data); err != nil || len(files) != 0 {
			t.Fatal("instance data changed before verifying the main config")
		}
	}
}

func TestLocalEngineBudget(t *testing.T) {
	// Local has a private environment. Ambient server settings must not change
	// the WAL backend, remove durability, or expand the native thread pools.
	t.Setenv("MQ_TYPE", "rocksmq")
	t.Setenv("AWS_DEFAULT_REGION", "ambient-region")
	t.Setenv("OMP_NUM_THREADS", "128")
	t.Setenv("QUERYNODE_MIGRATEDATATIMEOUT", "10s")
	t.Setenv("ETCD_UNSAFE_NO_FSYNC", "true")
	t.Setenv("WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXINTERVAL", "200ms")
	t.Setenv("WOODPECKER_CLIENT_SEGMENTAPPEND_QUEUESIZE", "10000")
	t.Setenv("WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXENTRIES", "10000")
	t.Setenv("MILVUS_LOCAL_MIRROR_MODEL", "")
	t.Setenv("MILVUS_LOCAL_LINGUA_URL", "")
	previous := runtime.GOMAXPROCS(1)
	defer runtime.GOMAXPROCS(previous)
	for _, budget := range []int{1, 2, 3, 8} {
		runtime.GOMAXPROCS(budget)
		a := fixture(t)
		// Don't depend on the default SDK port being free on a developer machine.
		l, err := net.Listen("tcp4", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		port := l.Addr().(*net.TCPAddr).Port
		l.Close()
		t.Setenv("MILVUS_LOCAL_PORT", strconv.Itoa(port))
		_, env, _, err := a.prepare()
		if err != nil {
			t.Fatal(err)
		}
		got := make(map[string]string)
		for _, entry := range env {
			key, value, ok := strings.Cut(entry, "=")
			if _, duplicate := got[key]; !ok || duplicate {
				t.Fatalf("invalid environment key %s", key)
			}
			got[key] = value
		}
		if got["AWS_DEFAULT_REGION"] != "us-east-1" || got["MINIO_REGION"] != got["AWS_DEFAULT_REGION"] ||
			os.Getenv("AWS_DEFAULT_REGION") != "ambient-region" {
			t.Error("embedded region must be explicit and private to the engine")
		}
		threads := min(budget, runtime.NumCPU(), 3)
		for key, want := range map[string]string{
			"MQ_TYPE": "woodpecker", "WOODPECKER_STORAGE_TYPE": "minio",
			"WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXINTERVAL": "3ms",
			"WOODPECKER_CLIENT_SEGMENTAPPEND_QUEUESIZE":         "1024",
			"WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXENTRIES":  "2048",
			"STREAMING_WALWRITEAHEADBUFFER_CAPACITY":            "16m",
			"GOMAXPROCS":                                        strconv.Itoa(threads), "OMP_NUM_THREADS": strconv.Itoa(min(2, threads)),
			"COMMON_BUILDINDEXTHREADPOOLRATIO": "1", "QUERYNODE_SEGCORE_INTERIMINDEX_BUILDPARALLELRATE": "1",
			"QUERYNODE_MIGRATEDATATIMEOUT": "0s",
			"GOGC":                         "30", "COMMON_GCHELPER_MAXIMUMGOGC": "30",
		} {
			if got[key] != want {
				t.Errorf("budget %d: %s = %q, want %q", budget, key, got[key], want)
			}
		}
		if _, ok := got["ETCD_UNSAFE_NO_FSYNC"]; ok {
			t.Error("inherited unsafe etcd setting")
		}
		modelDir, haveDir := got["MILVUS_LOCAL_MODEL_DIR"]
		source, haveURL := got["MILVUS_LOCAL_LINGUA_URL"]
		if haveDir != externalLingua || haveURL != externalLingua || source != "" ||
			(haveDir && modelDir != filepath.Join(a.root, "models")) {
			t.Fatal("missing mirror metadata must not change model cache availability")
		}
	}
}

func TestMetadata(t *testing.T) {
	a := fixture(t)
	c, e := a.loadInstance()
	if e != nil || c.Port != 19530 || c.Core != version {
		t.Fatalf("unexpected default instance or error %v", e)
	}
	c.S3 = 30101
	c.Peer = 30102
	c.Etcd = 30103
	path := filepath.Join(a.data, "instance.json")
	if e = writeJSON(path, c); e != nil {
		t.Fatal(e)
	}
	got, e := a.loadInstance()
	if e != nil || got != c {
		t.Fatalf("instance changed after reopen %v", e)
	}
	t.Setenv("MILVUS_LOCAL_PORT", "65536")
	if _, e = a.loadInstance(); e == nil {
		t.Fatal("invalid port accepted")
	}
	t.Setenv("MILVUS_LOCAL_PORT", "")
	c.Core = "future"
	if e = writeJSON(path, c); e != nil {
		t.Fatal(e)
	}
	if _, e = a.loadInstance(); e == nil {
		t.Fatal("accepted unknown data version")
	}
	if e = os.WriteFile(path, []byte("{"), 0600); e != nil {
		t.Fatal(e)
	}
	if _, e = a.loadInstance(); e == nil {
		t.Fatal("accepted malformed instance")
	}
	if e = os.Remove(path); e != nil {
		t.Fatal(e)
	}
	if e = os.Mkdir(filepath.Join(a.data, "objects"), 0700); e != nil {
		t.Fatal(e)
	}
	if _, e = a.loadInstance(); e == nil {
		t.Fatal("reinitialized orphaned objects")
	}
}

func TestOwnership(t *testing.T) {
	a := fixture(t)
	fake := process{PID: os.Getpid(), Token: nonce(16)}
	fake.Born, _ = startTicks(fake.PID)
	if fake.matches() {
		t.Fatal("unrelated process matched")
	}
	if e := writeJSON(filepath.Join(a.run, "process.json"), &fake); e != nil {
		t.Fatal(e)
	}
	if p, e := a.owner(); p != nil || e != nil {
		t.Fatal("stale record detected as active")
	}
	f, e := lock(filepath.Join(a.run, "live.lock"), true)
	if e != nil {
		t.Fatal(e)
	}
	defer f.Close()
	if p, e := a.owner(); p != nil || e == nil {
		t.Fatal("foreign lock should block startup")
	}
}
func TestUninstallForeignCommand(t *testing.T) {
	a := fixture(t)
	bin := filepath.Join(a.root, "milvus")
	if e := os.WriteFile(bin, []byte("unrelated"), 0700); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(filepath.Join(a.root, "bin-path"), []byte(bin), 0600); e != nil {
		t.Fatal(e)
	}
	if e := a.uninstall(); e == nil {
		t.Fatal("accepted unrelated command")
	}
	if b, e := os.ReadFile(bin); e != nil || string(b) != "unrelated" {
		t.Fatal("modified unrelated command")
	}
}
func TestCLIResponseHasNoPrivateFields(t *testing.T) {
	b, e := json.Marshal(reply{Status: "running", Ready: true, PID: 1, URI: "local"})
	if e != nil {
		t.Fatal(e)
	}
	var r map[string]any
	if e = json.Unmarshal(b, &r); e != nil {
		t.Fatal(e)
	}
	for _, field := range []string{"access_key", "secret_key", "token"} {
		if _, ok := r[field]; ok {
			t.Fatalf("unexpected field %s", field)
		}
	}
}

func TestUpdateRejectsBinaryScript(t *testing.T) {
	a := fixture(t)
	name := filepath.Join(t.TempDir(), "milvus.run")
	if err := os.WriteFile(name, []byte("\x7fELF"), 0600); err != nil {
		t.Fatal(err)
	}
	_, err := a.command([]string{"update", name}, true)
	var p *problem
	if !errors.As(err, &p) || p.Code != "installer_format" || !strings.Contains(p.Message, upgradeGuide) {
		t.Fatalf("unexpected update result: %v", err)
	}
}

func TestLifecycleLine(t *testing.T) {
	const uri = "http://127.0.0.1:29530"
	for _, tc := range []struct {
		r    reply
		want string
	}{
		{reply{Status: "running", Ready: true, URI: uri, PID: 123, Log: "log", Data: "data"}, "✓ Milvus is ready at " + uri},
		{reply{Status: "running", starting: true, URI: uri}, "Milvus is starting..."},
		{reply{Status: "running", URI: uri}, "Milvus is running but not ready."},
		{reply{Status: "stopped"}, "Milvus is stopped."},
	} {
		if got := tc.r.lifecycleLine(); got != tc.want {
			t.Errorf("lifecycleLine() = %q, want %q", got, tc.want)
		}
	}
}

func TestStartingKeepsRunningJSON(t *testing.T) {
	var previous string
	for _, starting := range []bool{false, true} {
		b, err := json.Marshal(reply{Status: "running", starting: starting})
		if err != nil {
			t.Fatal(err)
		}
		if starting && string(b) != previous {
			t.Errorf("starting changed status JSON from %s to %s", previous, b)
		}
		previous = string(b)
	}
}
