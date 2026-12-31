//go:build localbundle

package main

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestModelMirrorRefresh(t *testing.T) {
	a := fixture(t)
	path := filepath.Join(a.release, ".lingua-source")
	const explicit = "https://one-off.example/model?token=test"
	const mirror = "https://mirror.example/model"
	const next = "https://new.example/model"
	t.Setenv("MILVUS_LOCAL_LINGUA_URL", explicit)
	t.Setenv("MILVUS_LOCAL_MIRROR_MODEL", "")
	if a.linguaURL() != explicit {
		t.Fatal("explicit URL requires no metadata")
	}
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("explicit URL was persisted")
	}
	t.Setenv("MILVUS_LOCAL_MIRROR_MODEL", mirror)
	if a.linguaURL() != explicit {
		t.Fatal("mirror overrode the explicit URL")
	}
	if data, err := os.ReadFile(path); err != nil || string(data) != mirror+"\n" {
		t.Fatal("only the installer mirror should persist")
	}
	t.Setenv("MILVUS_LOCAL_LINGUA_URL", "")
	before, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("MILVUS_LOCAL_MIRROR_MODEL", next)
	if a.linguaURL() != next {
		t.Fatal("stale source took precedence over the new mirror")
	}
	after, err := os.Stat(path)
	if err != nil || os.SameFile(before, after) || after.Mode().Perm() != 0600 {
		t.Fatal("expected a private, atomically replaced mirror record")
	}
	if a.linguaURL() != next {
		t.Fatal("unchanged mirror lost")
	}
	if same, err := os.Stat(path); err != nil || !os.SameFile(after, same) {
		t.Fatal("unchanged mirror record was rewritten")
	}
	t.Setenv("MILVUS_LOCAL_MIRROR_MODEL", "")
	if a.linguaURL() != next {
		t.Fatal("restarted without the saved mirror")
	}
}
