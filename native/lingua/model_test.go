package lingua

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
)

func TestRequired(t *testing.T) {
	for param, want := range map[string]bool{
		"": false,
		`{"tokenizer":"standard","filter":["lingua"]}`:                                                                                                     false,
		`{"tokenizer":{"type":"language_identifier","identifier":"whatlang"}}`:                                                                             false,
		`{"tokenizer":{"type":"language_identifier","identifier":"lingua"}}`:                                                                               true,
		`{"tokenizer":{"type":"language_identifier","identifier":{"type":"l\u0069ngua"}}}`:                                                                 true,
		`{"tokenizer":{"type":"language_identifier","analyzers":{"default":{"tokenizer":{"type":"language_identifier","identifier":{"type":"lingua"}}}}}}`: true,
		`{"tokenizer":{"type":"language_identifier","identifier":[]}}`:                                                                                     false,
		`{"tokenizer":{"type":"language_identifier","identifier":"lingua"}`:                                                                                false,
	} {
		if got := required(param); got != want {
			t.Errorf("%s got %v", param, got)
		}
	}
}

func TestFetch(t *testing.T) {
	const data = "model:test"
	hash := sha256.Sum256([]byte(data))
	model := resource{"test.bin", hex.EncodeToString(hash[:]), int64(len(data))}
	dir := filepath.Join(t.TempDir(), "models")
	var requests atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		switch r.URL.Path {
		case "/short":
			w.Write([]byte("abc"))
		case "/long":
			w.Write([]byte(data + "xx"))
		case "/bad":
			w.Write([]byte(strings.Repeat("z", len(data))))
		case "/ok":
			w.Write([]byte(data))
		case "/redir":
			http.Redirect(w, r, "/ok", http.StatusFound)
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()
	for _, s := range []string{"/short", "/long", "/bad", "/404", "/redir"} {
		if _, e := model.resolve(dir, srv.URL+s); e == nil {
			t.Fatal(s)
		}
		if got, err := os.ReadDir(dir); err != nil || len(got) != 0 {
			t.Fatalf("Partial cache: %v %v", got, err)
		}
	}
	path := filepath.Join(dir, model.name)
	if e := os.WriteFile(path, []byte("invalid"), 0600); e != nil {
		t.Fatal(e)
	}
	if _, e := model.resolve(dir, srv.URL+"/bad"); !errors.Is(e, errInvalid) {
		t.Fatal(e)
	}
	if content, e := os.ReadFile(path); e != nil || string(content) != "invalid" {
		t.Fatal("unverified download replaced old cache")
	}
	f, e := model.resolve(dir, srv.URL+"/ok")
	if e != nil {
		t.Fatal(e)
	}
	f.Close()
	n := requests.Load()
	f, e = model.resolve(dir, srv.URL+"/offline")
	if e != nil || requests.Load() != n {
		t.Fatal(e)
	}
	f.Close()
	info, e := os.Stat(path)
	if e != nil || info.Mode().Perm() != 0400 {
		t.Fatal(e)
	}
	if e := os.Remove(path); e != nil {
		t.Fatal(e)
	}
	original := filepath.Join(t.TempDir(), "model")
	if e := os.WriteFile(original, []byte(data), 0600); e != nil {
		t.Fatal(e)
	}
	f, e = model.resolve(dir, "file://"+original)
	if e != nil {
		t.Fatal(e)
	}
	f.Close()
	if e = os.Remove(path); e != nil {
		t.Fatal(e)
	}
	if e = os.Symlink(original, path); e != nil {
		t.Fatal(e)
	}
	if _, e = model.resolve(dir, srv.URL+"/ok"); e == nil {
		t.Fatal("followed model symlink")
	}
	alias := filepath.Join(t.TempDir(), "models")
	if e = os.Symlink(dir, alias); e != nil {
		t.Fatal(e)
	}
	if _, e = model.resolve(alias, srv.URL+"/ok"); !errors.Is(e, errUnsafe) {
		t.Fatal(e)
	}
}

func TestSource(t *testing.T) {
	for _, raw := range []string{"", "ftp://example.invalid/file", "http://example.invalid/file", "https://user:pass@example.invalid/file", "file://remote/dir", "file:relative", "http://127.0.0.1.fake.invalid/"} {
		if _, e := source(raw); !errors.Is(e, errSource) {
			t.Errorf("%s got %v", raw, e)
		}
	}
}
