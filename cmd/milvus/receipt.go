package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"io/fs"
	"maps"
	"os"
	"path/filepath"
	"regexp"
	"strings"
)

// receipt.json is a Local envelope. Leave the official backup tree untouched
// so it can also be read directly by milvus-backup.
type receipt struct {
	Name        string            `json:"name"`
	Original    string            `json:"original"`
	Format      string            `json:"format"`
	Collections int               `json:"collections"`
	Files       int               `json:"files"`
	Hashes      map[string]string `json:"sha256"`
}

var identifier = regexp.MustCompile(`^[A-Za-z_][A-Za-z_0-9]*$`)

func transferDir(dir, home string, create bool) (string, error) {
	path, err := filepath.Abs(dir)
	if err != nil {
		return "", err
	}
	parent, err := filepath.EvalSymlinks(filepath.Dir(path))
	if err != nil {
		return "", err
	}
	path = filepath.Join(parent, filepath.Base(path))
	if path == "/" || path == home || strings.HasPrefix(path, home+"/") {
		return "", fail("backup_path", "Use a directory outside the installation")
	}
	if create {
		if err := os.Mkdir(path, 0700); err != nil {
			return "", fail("backup_path", "Choose a new, writable backup directory (%s)", path)
		}
	} else if st, err := os.Lstat(path); err != nil || !st.IsDir() {
		return "", fail("backup_path", "Expected a Local backup directory")
	}
	return path, nil
}

func archiveHashes(dir string) (map[string]string, error) {
	hashes := make(map[string]string)
	err := filepath.WalkDir(dir, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		name, err := filepath.Rel(dir, path)
		if err != nil || !validArchiveName(name) || !d.Type().IsRegular() {
			return fail("backup_invalid", "Unsafe backup file")
		}
		if name == "receipt.json" {
			return nil
		}
		f, err := os.Open(path)
		if err != nil {
			return err
		}
		defer f.Close()
		hash := sha256.New()
		if _, err = io.Copy(hash, f); err != nil {
			return err
		}
		hashes[name] = hex.EncodeToString(hash.Sum(nil))
		return nil
	})
	return hashes, err
}

func (r *receipt) check(dir string, create bool) error {
	invalid := fail("backup_invalid", "Missing or invalid backup receipt or metadata")
	if !create {
		p := filepath.Join(dir, "receipt.json")
		if st, err := os.Lstat(p); err != nil || !st.Mode().IsRegular() {
			return invalid
		}
		raw, err := os.ReadFile(p)
		if err != nil || json.Unmarshal(raw, r) != nil {
			return invalid
		}
	}
	if !identifier.MatchString(r.Name) || !identifier.MatchString(r.Original) ||
		!(r.Format == "snapshot" && r.Name == r.Original || r.Format == "binlog" && r.Name == r.Original+"_folded") {
		return invalid
	}
	hashes, err := archiveHashes(dir)
	if err != nil {
		return err
	}
	if !create && (r.Files != len(hashes) || !maps.Equal(hashes, r.Hashes)) {
		return fail("backup_checksum", "Backup files have changed since export")
	}
	name := r.Name + "/meta/full_meta.json"
	if hashes[name] == "" {
		return invalid
	}
	raw, err := os.ReadFile(filepath.Join(dir, name))
	var meta struct {
		Name        string            `json:"name"`
		Format      string            `json:"format"`
		Collections []json.RawMessage `json:"collection_backups"`
	}
	meta.Format = "binlog"
	if err != nil || json.Unmarshal(raw, &meta) != nil || meta.Name != r.Name || meta.Format != r.Format || len(meta.Collections) == 0 {
		return invalid
	}
	if create {
		r.Collections = len(meta.Collections)
		r.Files = len(hashes)
		r.Hashes = hashes
		return writeJSON(filepath.Join(dir, "receipt.json"), r)
	}
	if r.Collections != len(meta.Collections) {
		return invalid
	}
	return nil
}
