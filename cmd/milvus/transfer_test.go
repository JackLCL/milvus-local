package main

import (
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

func transferEnv(t *testing.T) {
	t.Helper()
	t.Setenv("TARGET_S3_ACCESS_KEY", "fixture-access")
	t.Setenv("TARGET_S3_SECRET_KEY", "fixture-secret")
	t.Setenv("TARGET_S3_REGION", "")
	t.Setenv("TARGET_MILVUS_USER", "")
	t.Setenv("TARGET_MILVUS_PASSWORD", "")
	t.Setenv("ZILLIZ_CLOUD_API_KEY", "fixture-cloud")
	t.Setenv("MILVUS_CLOUD_ENDPOINT", "")
}

func TestTransferOptions(t *testing.T) {
	transferEnv(t)
	backup, err := parseTransfer("backup", nil)
	if err != nil || !backup.create || backup.format != "snapshot" || backup.dir != "backup" {
		t.Fatalf("backup defaults: %v", err)
	}
	opts, err := parseTransfer("backup", []string{"--filter", "default.notes", "my folder", "--format=binlog"})
	if err != nil || !opts.create || opts.dir != "my folder" || opts.filter != "default.notes" || opts.format != "binlog" {
		t.Fatalf("backup flags: %v", err)
	}
	restore, err := parseTransfer("restore", []string{"old", "--suffix=_copy", "--strategy", "per_seg"})
	if err != nil || restore.create || restore.dir != "old" || restore.strategy != "per_seg" || restore.suffix != "_copy" {
		t.Fatalf("restore: %v", err)
	}

	target, err := parseTransfer("migrate", strings.Fields("--uri http://127.0.0.1 --bucket bucket --storage=https://objects.test"))
	if err != nil || !target.create || !strings.HasPrefix(target.dir, "backup-") || target.format != "snapshot" {
		t.Fatalf("fresh migration: %v", err)
	}
	d := target.target
	if d.objects.Region != "us-east-1" || d.storage["rootPath"] != "files" || d.storage["useSSL"] != true || d.storage["port"] != 443 || d.grpc["port"] != 19530 || d.grpc["tlsMode"] != "disabled" {
		t.Error("invalid target defaults")
	}

	t.Setenv("MILVUS_CLOUD_ENDPOINT", "http://127.0.0.1:8080")
	cloud, err := parseTransfer("migrate", []string{"old", "--cloud=cluster-01"})
	if err != nil || cloud.create || cloud.dir != "old" || cloud.cloud != "cluster-01" || cloud.cloudAPI != "http://127.0.0.1:8080" {
		t.Fatalf("cloud options: %v", err)
	}
	for _, action := range []string{"backup", "restore", "migrate"} {
		r, err := (install{}).transfer(action, []string{"--help"})
		if err != nil || r.Status != "help" || r.Message != transferHelp {
			t.Errorf("unexpected %s help", action)
		}
	}
}

func TestTransferInvalidOptions(t *testing.T) {
	transferEnv(t)
	const remote = "migrate --uri https://milvus.test --storage https://store.test --bucket bucket"
	for _, cmd := range []string{
		"backup first second", "backup --unknown value", "backup --format", "backup --format=auto",
		"backup --format binlog --format=snapshot", "backup --filter --format binlog", "backup --suffix invalid",
		"restore", "restore old --filter notes", "restore old --format snapshot", "restore old --suffix=",
		"restore old --suffix ../other", "restore old --suffix 1bad",
		"migrate old", "migrate --cloud ../cluster", "migrate --cloud cluster --suffix _copy",
		"migrate old --cloud cluster --format snapshot", "migrate --uri https://milvus.test --bucket bucket",
		remote + " --root ../bad", remote + " --cloud cluster", remote + " --password fixture-secret",
		strings.Replace(remote, "bucket bucket", "bucket bad/bucket", 1),
	} {
		args := strings.Fields(cmd)
		_, err := parseTransfer(args[0], args[1:])
		if err == nil {
			t.Errorf("accepted %q", cmd)
			continue
		}
		expectToolError(t, err, "usage")
		if strings.Contains(err.Error(), "fixture-secret") {
			t.Error("credential returned in usage error")
		}
	}
	for _, key := range []string{"TARGET_S3_ACCESS_KEY", "TARGET_S3_SECRET_KEY", "TARGET_MILVUS_USER", "TARGET_MILVUS_PASSWORD", "ZILLIZ_CLOUD_API_KEY", "MILVUS_CLOUD_ENDPOINT"} {
		t.Run(key, func(t *testing.T) {
			cmd := remote
			value := ""
			switch key {
			case "TARGET_MILVUS_USER", "TARGET_MILVUS_PASSWORD":
				value = "unpaired"
			case "ZILLIZ_CLOUD_API_KEY":
				cmd = "migrate --cloud cluster"
			case "MILVUS_CLOUD_ENDPOINT":
				cmd = "migrate --cloud cluster"
				value = "https://example.test"
			}
			t.Setenv(key, value)
			_, err := parseTransfer("migrate", strings.Fields(cmd)[1:])
			expectToolError(t, err, "usage")
		})
	}
	for _, raw := range []string{"http://remote.test:19530", "http://127.0.0.1.example.test", "https://user:fixture-secret@server.test", "https://server.test:65536", "https://server.test:0", "https://server.test/sub", "https://server.test?key=fixture-secret", "https://server.test#fragment"} {
		_, _, err := endpoint(raw, 19530)
		expectToolError(t, err, "usage")
		if strings.Contains(err.Error(), "fixture-secret") {
			t.Error("credential returned in endpoint error")
		}
	}
}

func TestTransferStrategies(t *testing.T) {
	for format, strategies := range map[string][]string{"snapshot": {"restore_snap", "import_snap"}, "binlog": {"merged_seg", "per_seg"}} {
		for _, value := range []string{"", "restore_snap", "import_snap", "merged_seg", "per_seg", "auto"} {
			o := transferOptions{format: format, strategy: value}
			err := o.checkStrategy()
			if value != "" && value != strategies[0] && value != strategies[1] {
				expectToolError(t, err, "usage")
				continue
			}
			if value == "" {
				value = strategies[0]
			}
			if err != nil || o.strategy != value {
				t.Fatalf("unexpected %s strategy %q: %v", format, o.strategy, err)
			}
		}
	}
}

func TestTransferDirectories(t *testing.T) {
	root := t.TempDir()
	home := filepath.Join(root, "home")
	alias := filepath.Join(root, "alias")
	if err := os.Mkdir(home, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(home, alias); err != nil {
		t.Fatal(err)
	}
	for _, dir := range []string{"/", home, alias, filepath.Join(home, "data"), filepath.Join(alias, "data")} {
		for _, create := range []bool{false, true} {
			_, err := transferDir(dir, home, create)
			expectToolError(t, err, "backup_path")
		}
	}
	dir, err := transferDir(filepath.Join(root, "home-backup"), home, true)
	if err != nil {
		t.Fatal(err)
	}
	if st, err := os.Stat(dir); err != nil || st.Mode().Perm() != 0700 {
		t.Fatal("backup must be private")
	}
	_, err = transferDir(dir, home, true)
	expectToolError(t, err, "backup_path")
	if _, err := transferDir(dir, home, false); err != nil {
		t.Fatal(err)
	}
}

func receiptFixture(t *testing.T, format string) (string, receipt) {
	t.Helper()
	dir := t.TempDir()
	r := receipt{Original: "sample", Name: "sample", Format: format}
	meta := settings{"collection_backups": []settings{{"name": "notes"}}}
	if format == "binlog" {
		r.Name += "_folded" // Native binlog metadata can omit format.
	} else {
		meta["format"] = format
	}
	meta["name"] = r.Name
	if err := os.MkdirAll(filepath.Join(dir, r.Name, "meta"), 0700); err != nil {
		t.Fatal(err)
	}
	if err := writeJSON(filepath.Join(dir, r.Name, "meta/full_meta.json"), meta); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, r.Name, "rows"), []byte("payload"), 0600); err != nil {
		t.Fatal(err)
	}
	return dir, r
}

func TestTransferReceiptRoundTrip(t *testing.T) {
	for _, format := range []string{"snapshot", "binlog"} {
		dir, r := receiptFixture(t, format)
		if err := r.check(dir, true); err != nil {
			t.Fatal(err)
		}
		if r.Collections != 1 || r.Files != 2 || len(r.Hashes) != 2 || r.Hashes[r.Name+"/rows"] != fmt.Sprintf("%x", sha256.Sum256([]byte("payload"))) {
			t.Fatal("incorrect receipt")
		}
		var loaded receipt
		if err := loaded.check(dir, false); err != nil || !reflect.DeepEqual(loaded, r) {
			t.Fatalf("failed to verify %s receipt: %v", format, err)
		}
	}
}

func TestTransferReceiptTampering(t *testing.T) {
	for _, change := range []string{"changed", "added", "removed", "symlink", "receipt-link", "malformed", "traversal", "count", "digest"} {
		t.Run(change, func(t *testing.T) {
			dir, r := receiptFixture(t, "snapshot")
			if err := r.check(dir, true); err != nil {
				t.Fatal(err)
			}
			file := filepath.Join(dir, r.Name, "rows")
			manifest := filepath.Join(dir, "receipt.json")
			code := "backup_invalid"
			var err error
			switch change {
			case "changed":
				code = "backup_checksum"
				err = os.WriteFile(file, []byte("changed"), 0600)
			case "added":
				code = "backup_checksum"
				err = os.WriteFile(file+".new", nil, 0600)
			case "removed":
				code = "backup_checksum"
				err = os.Remove(file)
			case "symlink":
				err = os.Symlink(t.TempDir(), file+".link")
			case "receipt-link":
				if err = os.Rename(manifest, manifest+".real"); err == nil {
					err = os.Symlink(manifest+".real", manifest)
				}
			case "malformed":
				err = os.WriteFile(manifest, []byte("{"), 0600)
			case "traversal":
				r.Name, r.Original = "../sample", "../sample"
				err = writeJSON(manifest, r)
			case "count":
				r.Collections++
				err = writeJSON(manifest, r)
			case "digest":
				code = "backup_checksum"
				r.Hashes[r.Name+"/rows"] = "000"
				err = writeJSON(manifest, r)
			}
			if err != nil {
				t.Fatal(err)
			}
			var loaded receipt
			expectToolError(t, loaded.check(dir, false), code)
		})
	}
}

func TestTransferReceiptRejectsWrongMetadata(t *testing.T) {
	for _, meta := range []string{`{}`, `{"name":"other","format":"snapshot","collection_backups":[{}]}`, `{"name":"sample","format":"binlog","collection_backups":[{}]}`, `{"name":"sample","format":"snapshot","collection_backups":[]}`} {
		dir, r := receiptFixture(t, "snapshot")
		if err := os.WriteFile(filepath.Join(dir, r.Name, "meta/full_meta.json"), []byte(meta), 0600); err != nil {
			t.Fatal(err)
		}
		expectToolError(t, r.check(dir, true), "backup_invalid")
		if _, err := os.Stat(filepath.Join(dir, "receipt.json")); !os.IsNotExist(err) {
			t.Error("invalid receipt published")
		}
	}
}

func TestTransferBackupConfig(t *testing.T) {
	transferEnv(t)
	t.Setenv("TARGET_MILVUS_USER", "fixture-user")
	t.Setenv("TARGET_MILVUS_PASSWORD", "fixture-password")
	t.Setenv("TARGET_S3_REGION", "test-region")
	o, err := parseTransfer("migrate", strings.Fields("old --uri https://target.test --storage http://127.0.0.1:18000 --bucket example --root data/files"))
	if err != nil {
		t.Fatal(err)
	}
	d := o.target
	d.metrics = "http://127.0.0.1:9001"
	cfg := d.config("archive", "stage", true)
	mv := cfg["milvus"].(settings)
	backup := cfg["backup"].(settings)
	store := backup["storage"].(settings)
	if cfg["configVersion"] != "v2" || mv["grpc"].(settings)["tlsMode"] != "server" || mv["user"] != "fixture-user" || mv["password"] != "fixture-password" || mv["management"].(settings)["endpoint"] != d.metrics {
		t.Error("incorrect server configuration")
	}
	if mv["storage"].(settings)["rootPath"] != "data/files" || store["rootPath"] != "stage" || store["port"] != 18000 || store["useSSL"] != false || store["region"] != "test-region" || store["auth"].(settings)["secretAccessKey"] != "fixture-secret" || backup["pauseGC"] != true {
		t.Error("incorrect staged S3 configuration")
	}
	offline := deployment{}.config("archive", "", false)
	disk := offline["backup"].(settings)
	if offline["milvus"] != nil || disk["pauseGC"] != false || !reflect.DeepEqual(disk["storage"], settings{"provider": "local", "rootPath": "archive"}) {
		t.Fatal("offline operations must not include deployment secrets")
	}
}

func TestTransferChildIsolation(t *testing.T) {
	transferEnv(t)
	t.Setenv("AWS_SECRET_ACCESS_KEY", "fixture-aws")
	t.Setenv("MILVUS_USER", "unrelated")
	t.Setenv("SSL_CERT_FILE", "/fixture-ca")
	runner := backupRunner{work: t.TempDir()}
	runner.path = filepath.Join(runner.work, "tool")
	// Only synthetic credentials are used. Check what the child can see,
	// then mimic noisy success and error logs from the upstream tool.
	const child = `#!/bin/sh
set -eu
test "$1" = --config && test "$2" = "$HOME/backup.yaml" || exit 10
test "$HOME" = "$TMPDIR" && test "$SSL_CERT_FILE" = /fixture-ca || exit 11
test "$(stat -c %a "$2")" = 600 || exit 12
case "$*" in *fixture-access*|*fixture-secret*|*fixture-password*|*fixture-cloud*) exit 13;; esac
if env | grep -Eq '^(TARGET_|AWS_|MILVUS_)'; then exit 14; fi
if [ "$3" = migrate ]; then
    test "$ZILLIZ_CLOUD_API_KEY" = fixture-cloud
    if grep -q fixture- "$2"; then exit 15; fi
    echo "fixture-cloud private diagnostic" >&2
    if [ "$4" = submit ]; then echo "migration job id: job-123_abc."; fi
else
    test -z "${ZILLIZ_CLOUD_API_KEY+x}"
    grep -q fixture-secret "$2"
    if [ "$3" = restore ]; then
        echo "permission denied fixture-secret" >&2
        echo "fixture-password"
        exit 1
    fi
fi
`
	if err := os.WriteFile(runner.path, []byte(child), 0700); err != nil {
		t.Fatal(err)
	}
	private := settings{"credential": "fixture-secret"}
	if job, err := runner.run(private, "create"); err != nil || job != "" {
		t.Fatalf("child isolation failed: %v", err)
	}
	_, err := runner.run(private, "restore")
	expectToolError(t, err, "backup_tool")
	if strings.Contains(err.Error(), "fixture-") || !strings.Contains(err.Error(), "check access permissions") {
		t.Error("child logs were echoed or safe hint was lost")
	}
	public := deployment{}.config("archive", "", false)
	if job, err := runner.run(public, "migrate", "submit"); err != nil || job != "job-123_abc" {
		t.Fatalf("cloud job parsing failed: %v", err)
	}
	_, err = runner.run(public, "migrate", "unknown")
	expectToolError(t, err, "cloud_job")
	if strings.Contains(err.Error(), "fixture-") {
		t.Error("child cloud logs exposed")
	}
}

func TestTransferValidatesBeforeToolDownload(t *testing.T) {
	transferEnv(t)
	t.Setenv("MILVUS_BACKUP_URL", "invalid")
	a := fixture(t)
	dir, r := receiptFixture(t, "snapshot")
	if err := r.check(dir, true); err != nil {
		t.Fatal(err)
	}
	args := []string{dir, "--uri", "https://target.test", "--storage", "https://store.test", "--bucket", "example"}
	_, err := a.transfer("migrate", append(args, "--strategy", "merged_seg"))
	expectToolError(t, err, "usage")
	if err := os.WriteFile(filepath.Join(dir, r.Name, "rows"), []byte("changed"), 0600); err != nil {
		t.Fatal(err)
	}
	_, err = a.transfer("migrate", args)
	expectToolError(t, err, "backup_checksum")
	_, err = a.transfer("migrate", []string{dir, "--cloud", "sample-cluster"})
	expectToolError(t, err, "backup_checksum")
}

func TestSnapshotReadiness(t *testing.T) {
	var reply string
	api := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/v2/vectordb/collections/list" || r.Header.Get("Authorization") != "Bearer test:secret" {
			t.Errorf("unexpected snapshot preflight")
		}
		fmt.Fprint(w, reply)
	}))
	defer api.Close()
	d := deployment{api: api.URL, user: "test", password: "secret"}
	for _, tc := range []struct {
		response      string
		ready, failed bool
	}{
		{`{"code":0,"data":[]}`, false, false},
		{`{"code":0,"data":["notes"]}`, true, false},
		{`{"code":403,"message":"secret"}`, false, true},
		{`{}`, false, true},
		{"", false, true},
	} {
		reply = tc.response
		ready, err := d.hasCollections()
		if (err != nil) != tc.failed || ready != tc.ready || (err != nil && strings.Contains(err.Error(), "secret")) {
			t.Fatalf("probe result %v, %v", ready, err)
		}
	}
}
