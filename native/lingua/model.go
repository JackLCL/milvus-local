// Package lingua resolves the immutable Milvus 3.0.8 CPU language resource.
// Only the engine of the compact build imports it.
package lingua

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const Name = "lingua-3.0.8-amd64.bin"
const length = 93229056
const digest = "528281446dd2eda498bde3448b7c0a6badf05551e1b8cdb23625d40733c76ef3"

// Follow the recursive analyzer grammar, including escaped JSON identifiers.
// Parse numbers exactly as tokens; unrelated large numeric options aren't
// a reason to skip an analyzer which serde_json will accept.
func required(params string) bool {
	if !strings.Contains(params, "lingua") && !strings.Contains(params, `\u`) {
		return false
	}
	var analyzer map[string]any
	dec := json.NewDecoder(strings.NewReader(params))
	dec.UseNumber()
	if dec.Decode(&analyzer) != nil {
		return false
	}
	return usesLingua(analyzer)
}

func usesLingua(a map[string]any) bool {
	t, _ := a["tokenizer"].(map[string]any)
	if t["type"] != "language_identifier" {
		return false
	}
	id, _ := t["identifier"].(map[string]any)
	if t["identifier"] == "lingua" || id["type"] == "lingua" {
		return true
	}
	nested, _ := t["analyzers"].(map[string]any)
	for _, val := range nested {
		sub, _ := val.(map[string]any)
		if usesLingua(sub) {
			return true
		}
	}
	return false
}

var (
	errSource   = errors.New("Lingua model requires HTTPS, loopback HTTP or a local file URL")
	errInvalid  = errors.New("invalid Lingua resource length or SHA-256")
	errDownload = errors.New("Lingua resource unavailable")
	errUnsafe   = errors.New("unsafe Lingua cache")
)

func openRegular(path string) (*os.File, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() {
		f.Close()
		return nil, errUnsafe
	}
	return f, nil
}

func https(u *url.URL) bool {
	return u.Scheme == "https" && u.Hostname() != "" && u.User == nil && u.Fragment == ""
}
func source(raw string) (io.ReadCloser, error) {
	u, e := url.Parse(raw)
	if e != nil || u.User != nil || u.Fragment != "" {
		return nil, errSource
	}
	if u.Scheme == "file" && u.Host == "" && filepath.IsAbs(u.Path) && u.RawQuery == "" {
		return openRegular(u.Path)
	}
	host := u.Hostname()
	loopback := u.Scheme == "http" && (host == "127.0.0.1" || host == "::1" || host == "localhost")
	if !loopback && !https(u) {
		return nil, errSource
	}
	client := &http.Client{Timeout: 2 * time.Minute, CheckRedirect: func(r *http.Request, via []*http.Request) error {
		if loopback || !https(r.URL) || len(via) >= 5 {
			return http.ErrUseLastResponse
		}
		return nil
	}}
	resp, e := client.Get(raw)
	if e != nil {
		return nil, errDownload
	}
	if resp.StatusCode != http.StatusOK {
		resp.Body.Close()
		return nil, errDownload
	}
	return resp.Body, nil
}

type resource struct {
	name, sha string
	size      int64
}

func (r resource) check(src io.Reader, dest io.Writer) error {
	h := sha256.New()
	n, e := io.Copy(io.MultiWriter(dest, h), io.LimitReader(src, r.size+1))
	if e != nil {
		return e
	}
	if n != r.size || hex.EncodeToString(h.Sum(nil)) != r.sha {
		return errInvalid
	}
	return nil
}

// The instance live lock already excludes other engines. The caller also
// serializes analyzer initialization within this process. Never truncate a
// cached inode; a live mapping may outlast a cache replacement.
func (r resource) resolve(dir, raw string) (*os.File, error) {
	if !filepath.IsAbs(dir) {
		return nil, errUnsafe
	}
	if e := os.Mkdir(dir, 0700); e != nil && !errors.Is(e, os.ErrExist) {
		return nil, e
	}
	st, e := os.Lstat(dir)
	if e != nil || !st.IsDir() || st.Mode().Perm()&0022 != 0 || st.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return nil, errUnsafe
	}
	path := filepath.Join(dir, r.name)
	f, e := openRegular(path)
	if e == nil {
		e = r.check(f, io.Discard)
		if e == nil {
			return f, nil
		}
		f.Close()
		if !errors.Is(e, errInvalid) {
			return nil, e
		}
	} else if !errors.Is(e, os.ErrNotExist) {
		return nil, e
	}
	tmp, e := os.CreateTemp(dir, ".lingua-")
	if e != nil {
		return nil, e
	}
	defer os.Remove(tmp.Name())
	defer tmp.Close()
	if raw == autoSource && r.name == Name && r.sha == digest && r.size == length {
		if e = upstream(tmp); e != nil {
			return nil, e
		}
		if e = r.check(io.NewSectionReader(tmp, 0, r.size+1), io.Discard); e != nil {
			return nil, e
		}
	} else {
		src, err := source(raw)
		if err != nil {
			return nil, err
		}
		defer src.Close()
		if e = r.check(src, tmp); e != nil {
			return nil, e
		}
	}
	if e = tmp.Chmod(0400); e != nil {
		return nil, e
	}
	if e = tmp.Sync(); e != nil {
		return nil, e
	}
	if e = tmp.Close(); e != nil {
		return nil, e
	}
	if e = os.Rename(tmp.Name(), path); e != nil {
		return nil, e
	}
	parent, e := os.Open(dir)
	if e != nil {
		return nil, e
	}
	defer parent.Close()
	if e = parent.Sync(); e != nil {
		return nil, e
	}
	// Return an immutable read-only descriptor, verified after reopening.
	f, e = openRegular(path)
	if e != nil {
		return nil, e
	}
	if e = r.check(f, io.Discard); e != nil {
		f.Close()
		return nil, e
	}
	return f, nil
}
