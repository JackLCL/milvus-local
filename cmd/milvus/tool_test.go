package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"testing"
)

func testBackupRelease(t *testing.T) (backupRelease, []byte) {
	t.Helper()
	var buf bytes.Buffer
	gz := gzip.NewWriter(&buf)
	w := tar.NewWriter(gz)
	const payload = "test fixture, never executed"
	for _, path := range []string{"LICENSE", backupToolName} {
		if err := w.WriteHeader(&tar.Header{Name: path, Mode: 0777, Size: int64(len(payload))}); err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write([]byte(payload)); err != nil {
			t.Fatal(err)
		}
	}
	if err := w.Close(); err != nil {
		t.Fatal(err)
	}
	if err := gz.Close(); err != nil {
		t.Fatal(err)
	}
	release := backupRelease{
		archiveSHA: fmt.Sprintf("%x", sha256.Sum256(buf.Bytes())),
		binarySHA:  fmt.Sprintf("%x", sha256.Sum256([]byte(payload))),
	}
	return release, buf.Bytes()
}

func expectToolError(t *testing.T, err error, code string) {
	t.Helper()
	var p *problem
	if !errors.As(err, &p) || p.Code != code {
		t.Fatalf("expected %s, got %v", code, err)
	}
}

func TestBackupToolOfflineCache(t *testing.T) {
	release, archive := testBackupRelease(t)
	path := filepath.Join(t.TempDir(), "archive with spaces.tar.gz")
	if err := os.WriteFile(path, archive, 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("MILVUS_BACKUP_URL", (&url.URL{Scheme: "file", Path: path}).String())
	root := t.TempDir()
	tool, err := release.ensure(root)
	if err != nil {
		t.Fatal(err)
	}
	if tool != filepath.Join(root, "tools", "milvus-backup", "0.6.4", "milvus-backup") {
		t.Fatal("unexpected cache path", tool)
	}
	st, err := os.Stat(tool)
	if err != nil || st.Mode() != 0700 {
		t.Fatalf("wrong tool permissions: %v, %v", st, err)
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if cached, err := release.ensure(root); err != nil || cached != tool {
		t.Fatalf("cache hit failed: %v", err)
	}
	if err := os.WriteFile(tool, []byte("tampered"), 0700); err != nil {
		t.Fatal(err)
	}
	_, err = release.ensure(root)
	expectToolError(t, err, "backup_checksum")
}

func TestBackupToolMirror(t *testing.T) {
	release, archive := testBackupRelease(t)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/valid":
			_, _ = w.Write(archive)
		case "/redirect":
			http.Redirect(w, r, "/valid", http.StatusFound)
		default:
			http.NotFound(w, r)
		}
	}))
	defer server.Close()
	root := t.TempDir()
	t.Setenv("MILVUS_BACKUP_URL", server.URL+"/valid")
	// The public entry point must never accept a mirror's own executable.
	_, err := (install{root: root}).backupTool()
	expectToolError(t, err, "backup_checksum")
	wrong := release
	wrong.binarySHA = release.archiveSHA
	_, err = wrong.ensure(root)
	expectToolError(t, err, "backup_checksum")
	files, err := os.ReadDir(filepath.Join(root, "tools", backupToolName, backupToolVersion))
	if err != nil || len(files) != 0 {
		t.Fatalf("partial download left in cache: %v %v", files, err)
	}
	for _, path := range []string{"/missing", "/redirect"} {
		t.Setenv("MILVUS_BACKUP_URL", server.URL+path)
		_, err := release.ensure(root)
		expectToolError(t, err, "backup_download")
	}
	t.Setenv("MILVUS_BACKUP_URL", server.URL+"/valid")
	if _, err = release.ensure(root); err != nil {
		t.Fatal(err)
	}
}

func TestBackupToolRejectsUnsafeSources(t *testing.T) {
	release, _ := testBackupRelease(t)
	for _, raw := range []string{
		"file://remote/tmp/test", "file:relative", "/tmp/foo",
		"http://127.0.0.1.example/a", "http://127.0.0.1@host/a", "https://user@host/archive",
	} {
		t.Setenv("MILVUS_BACKUP_URL", raw)
		_, err := release.download()
		expectToolError(t, err, "backup_url")
	}
	root := t.TempDir()
	if err := os.Symlink(t.TempDir(), filepath.Join(root, "tools")); err != nil {
		t.Fatal(err)
	}
	_, err := release.ensure(root)
	expectToolError(t, err, "backup_cache")
}
