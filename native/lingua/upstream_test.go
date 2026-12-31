package lingua

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"testing"
)

func TestRecipe(t *testing.T) {
	pos := 0
	for _, a := range assets {
		if a.start != pos || a.end <= a.start || a.files == 0 || a.files >= 1<<len(filenames) || len(a.sha) != 64 {
			t.Fatalf("invalid entry %s", a.language)
		}
		pos = a.end
	}
	if pos != length {
		t.Fatal("missing slice")
	}
}
func TestArchiveBoundaries(t *testing.T) {
	var raw bytes.Buffer
	z := gzip.NewWriter(&raw)
	tr := tar.NewWriter(z)
	for _, key := range []string{"unrelated", filenames[0], filenames[1]} {
		if err := tr.WriteHeader(&tar.Header{Name: "lingua-test-language-model-1.2.0/models/" + key, Size: 5}); err != nil {
			t.Fatal(err)
		}
		if _, err := tr.Write([]byte("12345")); err != nil {
			t.Fatal(err)
		}
	}
	tr.Close()
	z.Close()
	hash := sha256.Sum256(raw.Bytes())
	a := asset{"test", hex.EncodeToString(hash[:]), 3, 2, 1, 6}
	f, err := os.CreateTemp(t.TempDir(), "test")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if err = a.writeTo(f, raw.Bytes()); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(f.Name())
	if err != nil || string(data) != "\x0034512" {
		t.Fatal("slice")
	}
	if a.writeTo(f, raw.Bytes()[1:]) == nil {
		t.Fatal("accepted unverified input")
	}
	a.end = 100
	if a.writeTo(f, raw.Bytes()) == nil {
		t.Fatal("accepted short model")
	}
}
