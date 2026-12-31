//go:build localbundle && portable

package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"testing"
)

func TestMovedPortableModel(t *testing.T) {
	var b bytes.Buffer
	z := gzip.NewWriter(&b)
	if err := tar.NewWriter(z).Close(); err != nil {
		t.Fatal(err)
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	prev := portableDefaults
	defer func() { portableDefaults = prev }()
	portableDefaults = b.String()
	root := t.TempDir()
	t.Setenv("MILVUS_LOCAL_HOME", filepath.Join(root, "instance"))
	t.Setenv("MILVUS_LOCAL_LINGUA_URL", "")
	t.Setenv("MILVUS_LOCAL_MIRROR_MODEL", "https://installer.example/model")
	first, err := openPortable(filepath.Join(root, "milvus"))
	if err != nil {
		t.Fatal(err)
	}
	dir := filepath.Join(root, "moved #2")
	if first.linguaURL() != "builtin:lingua-3.0.8-amd64" {
		t.Fatal("missing default upstream")
	}
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "lingua-3.0.8-amd64.bin"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	moved, err := openPortable(filepath.Join(dir, "milvus"))
	if err != nil {
		t.Fatal(err)
	}
	want := url.URL{Scheme: "file", Path: filepath.Join(dir, "lingua-3.0.8-"+runtime.GOARCH+".bin")}
	if moved.release != first.release || moved.linguaURL() != want.String() {
		t.Fatal("portable model did not follow the executable")
	}
	const explicit = "https://one-off.example/model"
	t.Setenv("MILVUS_LOCAL_LINGUA_URL", explicit)
	if moved.linguaURL() != explicit {
		t.Fatal("portable model overrode the explicit URL")
	}
	if data, err := os.ReadFile(filepath.Join(moved.release, ".lingua-source")); err != nil || string(data) != first.portableModel+"\n" {
		t.Fatal("portable launcher persisted an override")
	}
}
