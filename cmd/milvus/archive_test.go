package main

import (
	"crypto/md5"
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func archiveFixture(t *testing.T, handler http.HandlerFunc) objectStore {
	t.Helper()
	server := httptest.NewServer(handler)
	t.Cleanup(server.Close)
	return objectStore{Endpoint: server.URL, Bucket: "bucket", Access: "fixtureID", Secret: "fixtureSecret"}
}

func TestArchiveSigning(t *testing.T) {
	// Fixed synthetic requests, expected signatures from minio-py 7.2.20.
	s := objectStore{Region: "us-west-2", Access: "fixtureID", Secret: "fixtureSecret"}
	for _, tc := range []struct{ method, path, body, signature string }{
		{"GET", "/bucket/?continuation-token=abc%2B%25&list-type=2&prefix=backup%2Fa%20b%2F", "", "06ad952bd7f3e2a741ae295be7788b5c1969d7623feba91d07d918ea890e785d"},
		{"PUT", "/bucket/backup/a%20b/%E7%9B%AE%2B%25%3F", "hello", "d2f2afd8c0a3feaa636b17698ff0c3008d54236a226a26e62e788d8ab5898c7c"},
	} {
		req, err := http.NewRequest(tc.method, "http://127.0.0.1:9000"+tc.path, nil)
		if err != nil {
			t.Fatal(err)
		}
		if tc.method == "PUT" {
			req.Header.Set("If-None-Match", "*")
		}
		s.signArchive(req, fmt.Sprintf("%x", sha256.Sum256([]byte(tc.body))), time.Date(2025, 1, 2, 3, 4, 5, 0, time.UTC))
		if !strings.HasSuffix(req.Header.Get("Authorization"), "Signature="+tc.signature) {
			t.Fatalf("signature mismatch for %s", tc.method)
		}
	}
}

func TestArchiveRoundTrip(t *testing.T) {
	const prefix = "backup/fixture 1/"
	const token = "next +/%"
	names := []string{"a/目+%?", "meta/full_meta.json"}
	values := []string{"", strings.Repeat("snapshot", 30000)}
	objects := map[string]string{}
	var mu sync.Mutex
	s := archiveFixture(t, func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		if !strings.HasPrefix(r.Header.Get("Authorization"), "AWS4-HMAC-SHA256 Credential=fixtureID/") || r.Header.Get("X-Amz-Date") == "" {
			t.Error("missing signature")
		}
		q := r.URL.Query()
		if q.Get("list-type") == "2" {
			if q.Get("prefix") != prefix || strings.Contains(r.URL.RawQuery, "+") {
				t.Error("invalid prefix encoding")
			}
			fmt.Fprint(w, `<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">`)
			if len(objects) > 0 {
				i := 0
				if next := q.Get("continuation-token"); next != "" {
					if next != token {
						t.Error("invalid continuation token")
					}
					i = 1
				} else {
					fmt.Fprint(w, "<IsTruncated>true</IsTruncated><NextContinuationToken>"+token+"</NextContinuationToken>")
				}
				key := prefix + names[i]
				value := objects[key]
				fmt.Fprintf(w, `<Contents><Key>%s</Key><Size>%d</Size><ETag>"%x"</ETag></Contents>`, key, len(value), md5.Sum([]byte(value)))
			}
			fmt.Fprint(w, "</ListBucketResult>")
			return
		}
		key := strings.TrimPrefix(r.URL.Path, "/bucket/")
		if key == prefix+names[0] && !strings.HasSuffix(r.URL.EscapedPath(), "/%E7%9B%AE%2B%25%3F") {
			t.Error("incorrect escaping")
		}
		if r.Method == "PUT" {
			if r.Header.Get("If-None-Match") != "*" {
				t.Error("unsafe write")
			}
			data, err := io.ReadAll(r.Body)
			if err != nil || int64(len(data)) != r.ContentLength || fmt.Sprintf("%x", sha256.Sum256(data)) != r.Header.Get("X-Amz-Content-Sha256") {
				t.Error("size or hash mismatch")
			}
			objects[key] = string(data)
			return
		}
		value, ok := objects[key]
		if !ok {
			http.NotFound(w, r)
			return
		}
		tag := fmt.Sprintf(`"%x"`, md5.Sum([]byte(value)))
		if match := r.Header.Get("If-Match"); match != "" && match != tag {
			t.Error("wrong entity tag")
		}
		w.Header().Set("ETag", tag)
		io.WriteString(w, value)
	})
	src, dst := t.TempDir(), t.TempDir()
	for i, name := range names {
		file := filepath.Join(src, name)
		if err := os.MkdirAll(filepath.Dir(file), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(file, []byte(values[i]), 0600); err != nil {
			t.Fatal(err)
		}
	}
	if err := s.upload(prefix, src); err != nil {
		t.Fatal(err)
	}
	if err := s.upload(prefix, src); err == nil {
		t.Fatal("overwrote nonempty prefix")
	}
	if err := s.download(prefix, dst); err != nil {
		t.Fatal(err)
	}
	if err := s.download(prefix, dst); err == nil {
		t.Fatal("overwrote local files")
	}
	for i, name := range names {
		content, err := os.ReadFile(filepath.Join(dst, name))
		if err != nil || string(content) != values[i] {
			t.Fatalf("invalid object %d", i)
		}
	}
}

func TestArchiveRejectsInvalidKeysAndPages(t *testing.T) {
	pages := []string{"<Error/>", "<ListBucketResult/>", "<ListBucketResult><IsTruncated>true</IsTruncated><NextContinuationToken>repeat</NextContinuationToken></ListBucketResult>"}
	for _, key := range []string{"outside", "backup/", "backup/.", "backup/../outside", "backup//outside", "backup/a/../outside", `backup/..\outside`} {
		pages = append(pages, "<ListBucketResult><Contents><Key>"+key+"</Key><Size>0</Size></Contents></ListBucketResult>")
	}
	for _, body := range pages {
		s := archiveFixture(t, func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Query().Get("list-type") != "2" {
				t.Error("unexpected download")
			}
			io.WriteString(w, body)
		})
		if err := s.download("backup/", t.TempDir()); err == nil {
			t.Fatal("accepted malformed or empty listing")
		}
	}
}

func TestArchiveRejectsUnsafeSources(t *testing.T) {
	s := archiveFixture(t, func(w http.ResponseWriter, r *http.Request) { t.Error("unexpected network request") })
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "regular"), []byte("file"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(t.TempDir(), filepath.Join(root, "link")); err != nil {
		t.Fatal(err)
	}
	if s.upload("backup/", root) == nil || s.download("backup/", filepath.Join(root, "link")) == nil {
		t.Fatal("accepted symlink")
	}
	for _, prefix := range []string{"", "/", "../", "bad//", "bad", "backup/../"} {
		if s.download(prefix, t.TempDir()) == nil {
			t.Fatal("accepted invalid prefix")
		}
	}
	for _, endpoint := range []string{"http://example.org", "https://user:pass@bucket", "http://127.0.0.1/bucket", "https://example.org?x=y"} {
		s.Endpoint = endpoint
		if s.download("backup/", t.TempDir()) == nil {
			t.Fatal("accepted invalid endpoint")
		}
	}
}

func TestArchiveRefusesWriteRaceAndCorruption(t *testing.T) {
	for _, code := range []int{http.StatusConflict, http.StatusPreconditionFailed, http.StatusTemporaryRedirect, http.StatusOK} {
		s := archiveFixture(t, func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Query().Get("list-type") == "2" {
				io.WriteString(w, "<ListBucketResult/>")
				return
			}
			if r.Method == "PUT" {
				if r.Header.Get("If-None-Match") != "*" {
					t.Error("missing write precondition")
				}
				if code == http.StatusTemporaryRedirect {
					w.Header().Set("Location", "/fixtureSecret")
				}
				w.WriteHeader(code)
				if code != http.StatusOK {
					io.WriteString(w, r.Header.Get("Authorization"))
				}
				return
			}
			if code != http.StatusOK {
				t.Error("followed redirect or bad status")
			}
			io.WriteString(w, "bad")
		})
		src := t.TempDir()
		if err := os.WriteFile(filepath.Join(src, "sample"), []byte("abc"), 0600); err != nil {
			t.Fatal(err)
		}
		err := s.upload("backup/", src)
		if err == nil || strings.Contains(err.Error(), "fixture") {
			t.Fatalf("unsafe response: %v", err)
		}
	}
}

func TestArchiveRejectsBadDownload(t *testing.T) {
	for _, body := range []string{"a", "bad", "abcdef"} {
		s := archiveFixture(t, func(w http.ResponseWriter, r *http.Request) {
			const tag = `"900150983cd24fb0d6963f7d28e17f72"`
			if r.URL.Query().Get("list-type") == "2" {
				fmt.Fprintf(w, "<ListBucketResult><Contents><Key>backup/data</Key><Size>3</Size><ETag>%s</ETag></Contents></ListBucketResult>", tag)
				return
			}
			w.Header().Set("ETag", tag)
			io.WriteString(w, body)
		})
		dir := t.TempDir()
		if s.download("backup/", dir) == nil {
			t.Fatal("accepted corrupt object")
		}
		if _, err := os.Stat(filepath.Join(dir, "data")); !os.IsNotExist(err) {
			t.Fatal("left corrupt object")
		}
	}
}
