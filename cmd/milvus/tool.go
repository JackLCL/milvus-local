package main

import (
	"archive/tar"
	"compress/gzip"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"syscall"
	"time"
)

const backupToolVersion = "0.6.4"
const backupToolName = "milvus-backup"

type backupRelease struct {
	platform, archiveSHA, binarySHA string
}

// Archive hashes come from the upstream GitHub release assets. Pin the extracted
// binary separately so even an offline cache hit can be checked before use.
func (a install) backupTool() (string, error) {
	var release backupRelease
	switch runtime.GOOS + "/" + runtime.GOARCH {
	case "linux/amd64":
		release = backupRelease{
			"Linux_x86_64",
			"dd4c2a6181aba2b9c65b34d29f7cb9d23d425c6c60c9a0e1105377a68b972a1b",
			"272c42d4098a83fb6f77bb8d00c586ba1e9d5565a42be285229114c1b1be1677",
		}
	case "linux/arm64":
		release = backupRelease{
			"Linux_arm64",
			"f40da61862c2469efe0e2a6bb1d17166e157500b35a714cb1650b344764c0dfc",
			"926195adbe6cba877126284fd24ce43baee9cbcb1b20346005f3c54af1bbbab1",
		}
	default:
		return "", fail("backup_platform", "Milvus Backup requires Linux amd64 or arm64")
	}
	return release.ensure(a.root)
}

func backupHTTPS(u *url.URL) bool {
	return u.Scheme == "https" && u.Hostname() != "" && u.User == nil && u.Fragment == ""
}

func (r backupRelease) download() (io.ReadCloser, error) {
	src := os.Getenv("MILVUS_BACKUP_URL")
	if src == "" {
		src = "https://github.com/zilliztech/milvus-backup/releases/download/v" + backupToolVersion +
			"/milvus-backup_" + backupToolVersion + "_" + r.platform + ".tar.gz"
	}
	u, err := url.Parse(src)
	invalid := fail("backup_url", "MILVUS_BACKUP_URL must be an HTTPS, loopback HTTP or absolute file:/// archive URL")
	if err != nil || u.User != nil || u.Fragment != "" {
		return nil, invalid
	}
	if u.Scheme == "file" && u.Host == "" && filepath.IsAbs(u.Path) && u.RawQuery == "" {
		f, err := openToolFile(u.Path)
		if err != nil {
			return nil, fail("backup_download", "Cannot open Milvus Backup archive: %v", err)
		}
		return f, nil
	}
	host := u.Hostname()
	local := u.Scheme == "http" && (host == "127.0.0.1" || host == "::1" || host == "localhost")
	if !local && !backupHTTPS(u) {
		return nil, invalid
	}
	// The default transport respects system proxies and bypasses loopback.
	client := &http.Client{
		Timeout: 5 * time.Minute,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			if local || len(via) > 5 || !backupHTTPS(req.URL) {
				return http.ErrUseLastResponse
			}
			return nil
		},
	}
	resp, err := client.Get(src)
	if err != nil {
		// A signed mirror URL may contain credentials.
		return nil, fail("backup_download", "Cannot download Milvus Backup. Check the network, proxy or MILVUS_BACKUP_URL")
	}
	if resp.StatusCode != http.StatusOK {
		resp.Body.Close()
		return nil, fail("backup_download", "Milvus Backup download returned HTTP %d", resp.StatusCode)
	}
	return resp.Body, nil
}

func openToolFile(path string) (*os.File, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	if st, err := f.Stat(); err != nil || !st.Mode().IsRegular() {
		f.Close()
		return nil, fail("backup_cache", "Expected regular file %s", path)
	}
	return f, nil
}

func verifyToolBytes(dst io.Writer, src io.Reader, limit int64, want string) error {
	h := sha256.New()
	n, err := io.Copy(io.MultiWriter(h, dst), io.LimitReader(src, limit+1))
	if err != nil {
		return fail("backup_download", "Cannot copy Milvus Backup data: %v", err)
	}
	if n > limit || hex.EncodeToString(h.Sum(nil)) != want {
		return fail("backup_checksum", "Milvus Backup SHA-256 mismatch. Use the official %s archive for this architecture", backupToolVersion)
	}
	return nil
}

func (r backupRelease) ensure(root string) (string, error) {
	dir := root
	for _, name := range []string{"tools", backupToolName, backupToolVersion} {
		dir = filepath.Join(dir, name)
		if err := os.Mkdir(dir, 0700); err != nil && !errors.Is(err, os.ErrExist) {
			return "", fail("backup_cache", "Cannot create private tool directory: %v", err)
		}
		if st, err := os.Lstat(dir); err != nil || !st.IsDir() || st.Mode().Perm()&0077 != 0 {
			return "", fail("backup_cache", "Expected private tool directory %s", dir)
		}
	}
	path := filepath.Join(dir, backupToolName)
	f, err := openToolFile(path)
	if err == nil {
		defer f.Close()
		st, err := f.Stat()
		if err != nil || st.Mode() != 0700 || verifyToolBytes(io.Discard, f, 128<<20, r.binarySHA) != nil {
			return "", fail("backup_checksum", "Invalid cached Milvus Backup. Remove %s and retry", path)
		}
		return path, nil
	}
	if !errors.Is(err, os.ErrNotExist) {
		return "", fail("backup_cache", "Cannot read cached Milvus Backup: %v", err)
	}

	tmp, err := os.MkdirTemp(dir, ".download-")
	if err != nil {
		return "", fail("backup_cache", "Cannot stage Milvus Backup: %v", err)
	}
	defer os.RemoveAll(tmp)
	source, err := r.download()
	if err != nil {
		return "", err
	}
	defer source.Close()
	archive, err := os.CreateTemp(tmp, "archive-")
	if err != nil {
		return "", fail("backup_cache", "Cannot save Milvus Backup: %v", err)
	}
	defer archive.Close()
	if err := verifyToolBytes(archive, source, 40<<20, r.archiveSHA); err != nil {
		return "", err
	}
	if _, err := archive.Seek(0, io.SeekStart); err != nil {
		return "", fail("backup_cache", "Cannot read Milvus Backup: %v", err)
	}
	gz, err := gzip.NewReader(archive)
	if err != nil {
		return "", fail("backup_archive", "Invalid Milvus Backup gzip stream")
	}
	defer gz.Close()
	reader := tar.NewReader(gz)
	for {
		header, err := reader.Next()
		if err != nil {
			return "", fail("backup_archive", "Missing Milvus Backup executable in archive")
		}
		if header.Name != backupToolName || header.Typeflag != tar.TypeReg {
			continue
		}
		// Never interpret archive paths, symlinks or permissions on the host.
		out, err := os.CreateTemp(tmp, "binary-")
		if err != nil {
			return "", fail("backup_cache", "Cannot write Milvus Backup: %v", err)
		}
		err = verifyToolBytes(out, reader, 128<<20, r.binarySHA)
		if err == nil {
			err = out.Chmod(0700)
		}
		if err == nil {
			err = out.Sync()
		}
		if closeErr := out.Close(); err == nil {
			err = closeErr
		}
		if err == nil {
			err = os.Rename(out.Name(), path)
		}
		if err != nil {
			if _, ok := err.(*problem); ok {
				return "", err
			}
			return "", fail("backup_cache", "Cannot install Milvus Backup: %v", err)
		}
		return path, nil
	}
}
