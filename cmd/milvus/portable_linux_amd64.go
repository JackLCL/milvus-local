//go:build localbundle && portable

package main

import (
	"archive/tar"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"syscall"
)

// portableDefaults is generated at build time from the same pinned configs
// and notices as the .run release. No executable is unpacked or copied.
var portableDefaults string

func init() { bareInstall = openPortable }

func openPortable(exe string) (install, error) {
	if portableDefaults == "" {
		return install{}, fail("bad_defaults", "Use the portable artifact built by make compact")
	}
	bad := fail("invalid_home", "Choose a private, empty MILVUS_LOCAL_HOME for the portable binary")
	root := os.Getenv("MILVUS_LOCAL_HOME")
	home, e := os.UserHomeDir()
	if e != nil {
		return install{}, e
	}
	if root == "" {
		root = filepath.Join(home, ".milvus")
	}
	root = filepath.Clean(root)
	if !filepath.IsAbs(root) || root == "/" || root == filepath.Clean(home) || strings.ContainsAny(root, "\n:;$") {
		return install{}, bad
	}
	if e = os.MkdirAll(root, 0700); e != nil {
		return install{}, e
	}
	st, e := os.Lstat(root)
	if e != nil || !st.IsDir() || st.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) || st.Mode().Perm()&0077 != 0 {
		return install{}, bad
	}
	dir, e := os.Open(root)
	if e != nil {
		return install{}, e
	}
	defer dir.Close()
	if e = syscall.Flock(int(dir.Fd()), syscall.LOCK_EX); e != nil {
		return install{}, e
	}
	if !marker(root) {
		// A user can supply the stable configuration before the first launch.
		names, e := dir.Readdirnames(2)
		if (e != nil && !errors.Is(e, io.EOF)) || len(names) > 1 || (len(names) == 1 && names[0] != "config.yaml") {
			return install{}, bad
		}
		if len(names) == 1 {
			info, e := os.Lstat(filepath.Join(root, "config.yaml"))
			if e != nil || !info.Mode().IsRegular() {
				return install{}, bad
			}
		}
		if e = atomicWrite(filepath.Join(root, ".milvus-local"), []byte("milvus-local-v1\n")); e != nil {
			return install{}, e
		}
	}
	control, e := lock(filepath.Join(root, "control.lock"), false)
	if e != nil {
		return install{}, e
	}
	defer control.Close()
	for _, name := range []string{"releases", "data", "logs", "run"} {
		p := filepath.Join(root, name)
		if e = os.Mkdir(p, 0700); e != nil && !errors.Is(e, os.ErrExist) {
			return install{}, e
		}
		if info, e := os.Lstat(p); e != nil || !info.IsDir() {
			return install{}, bad
		}
	}
	sum := sha256.Sum256([]byte(portableDefaults))
	rel := filepath.Join(root, "releases", "portable-"+hex.EncodeToString(sum[:8]))
	a := installAt(root, rel)
	src := url.URL{Scheme: "file", Path: filepath.Join(filepath.Dir(exe), "lingua-3.0.8-amd64.bin")}
	a.portableModel = src.String()
	if _, err := os.Lstat(src.Path); errors.Is(err, os.ErrNotExist) {
		a.portableModel = "builtin:lingua-3.0.8-amd64"
	}
	current := filepath.Join(root, "current")
	if link, e := os.Readlink(current); e == nil {
		if link != rel || !marker(rel) {
			return install{}, fail("home_conflict", "This instance belongs to another build. Use its installed command or a separate MILVUS_LOCAL_HOME.")
		}
		return a, nil
	} else if !errors.Is(e, os.ErrNotExist) {
		return install{}, bad
	}
	live, e := lock(filepath.Join(a.run, "live.lock"), true)
	if e != nil {
		return install{}, e
	}
	defer live.Close()
	if _, e = os.Lstat(rel); errors.Is(e, os.ErrNotExist) {
		tmp, e := os.MkdirTemp(filepath.Join(root, "releases"), ".portable-")
		if e != nil {
			return install{}, e
		}
		defer os.RemoveAll(tmp)
		if e = initPortable(tmp, a.portableModel); e != nil {
			return install{}, e
		}
		if e = os.Rename(tmp, rel); e != nil {
			return install{}, e
		}
	} else if e != nil || !marker(rel) {
		return install{}, bad
	}
	// No command symlink is installed in PATH. The standard uninstaller only
	// removes registered links. A manually placed executable stays user-owned.
	if e = atomicWrite(filepath.Join(root, "bin-path"), []byte(filepath.Join(root, "bin", "milvus")+"\n")); e != nil {
		return install{}, e
	}
	if e = os.Symlink(rel, current); e != nil {
		return install{}, e
	}
	return a, dir.Sync()
}

func initPortable(dir, model string) error {
	z, e := gzip.NewReader(strings.NewReader(portableDefaults))
	if e != nil {
		return e
	}
	defer z.Close()
	tr := tar.NewReader(z)
	for {
		h, e := tr.Next()
		if errors.Is(e, io.EOF) {
			break
		}
		if e != nil {
			return e
		}
		if !filepath.IsLocal(h.Name) || (!strings.HasPrefix(h.Name, "configs/") && !strings.HasPrefix(h.Name, "notices/")) || h.Typeflag != tar.TypeReg || h.Size > 4<<20 {
			return fail("bad_defaults", "Invalid portable config archive")
		}
		p := filepath.Join(dir, h.Name)
		if e = os.MkdirAll(filepath.Dir(p), 0700); e != nil {
			return e
		}
		b, e := io.ReadAll(tr)
		if e != nil {
			return e
		}
		if e = os.WriteFile(p, b, 0600); e != nil {
			return e
		}
	}
	if _, e = io.Copy(io.Discard, z); e != nil {
		return e
	}
	if e = os.WriteFile(filepath.Join(dir, ".lingua-source"), []byte(model+"\n"), 0600); e != nil {
		return e
	}
	return os.WriteFile(filepath.Join(dir, ".milvus-local"), []byte("milvus-local-v1\n"), 0600)
}
