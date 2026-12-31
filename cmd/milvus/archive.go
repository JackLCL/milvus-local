package main

import (
	"crypto/hmac"
	"crypto/md5"
	"crypto/sha256"
	"encoding/hex"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// The portable snapshot path needs only ListObjectsV2, GetObject and a
// create-only, single-part PutObject. Keep credentials out of URLs and errors.
type objectStore struct {
	Endpoint string
	Bucket   string
	Region   string
	Access   string
	Secret   string
}

const archiveObjectLimit = 5 << 30

var archiveHTTP = &http.Client{
	Transport: &http.Transport{
		DisableCompression:    true,
		TLSHandshakeTimeout:   15 * time.Second,
		ResponseHeaderTimeout: 45 * time.Second,
		IdleConnTimeout:       30 * time.Second,
	},
	Timeout:       30 * time.Minute,
	CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
}

func validArchiveName(name string) bool {
	return name != "." && fs.ValidPath(name) && !strings.ContainsAny(name, "\x00\r\n\\")
}

func (s objectStore) openArchive(prefix, dir string) (*os.Root, error) {
	u, err := url.Parse(s.Endpoint)
	if err != nil || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		(u.EscapedPath() != "" && u.EscapedPath() != "/") ||
		(u.Scheme != "https" && !(u.Scheme == "http" && (net.ParseIP(u.Hostname()).IsLoopback() || u.Hostname() == "localhost"))) {
		return nil, errors.New("invalid S3 endpoint (use HTTPS or loopback HTTP)")
	}
	if !validArchiveName(s.Bucket) || strings.Contains(s.Bucket, "/") || s.Access == "" || s.Secret == "" ||
		strings.ContainsAny(s.Access+s.Region, " /,\r\n\t") {
		return nil, errors.New("invalid S3 bucket or credentials")
	}
	if !strings.HasSuffix(prefix, "/") || len(prefix) >= 1024 || !validArchiveName(strings.TrimSuffix(prefix, "/")) {
		return nil, errors.New("invalid S3 archive prefix")
	}
	abs, err := filepath.Abs(dir)
	if err != nil || dir == "" || abs == "/" {
		return nil, errors.New("invalid archive directory")
	}
	resolved, err := filepath.EvalSymlinks(abs)
	if err != nil || resolved != abs {
		return nil, errors.New("archive directory must exist and contain no symlinks")
	}
	return os.OpenRoot(abs)
}

// The signed headers are a fixed, lexically sorted set. Query values and
// object keys are escaped once using S3's RFC 3986 representation.
func (s objectStore) signArchive(req *http.Request, digest string, now time.Time) {
	region := s.Region
	if region == "" {
		region = "us-east-1"
	}
	timestamp := now.UTC().Format("20060102T150405Z")
	scope := timestamp[:8] + "/" + region + "/s3/aws4_request"
	req.Header.Set("X-Amz-Date", timestamp)
	req.Header.Set("X-Amz-Content-Sha256", digest)
	headers, names := "host:"+req.URL.Host+"\n", "host"
	for _, k := range []string{"if-match", "if-none-match", "x-amz-content-sha256", "x-amz-date"} {
		if v := req.Header.Get(k); v != "" {
			headers += k + ":" + v + "\n"
			names += ";" + k
		}
	}
	canonical := strings.Join([]string{req.Method, req.URL.EscapedPath(), req.URL.RawQuery, headers, names, digest}, "\n")
	toSign := "AWS4-HMAC-SHA256\n" + timestamp + "\n" + scope + "\n" + fmt.Sprintf("%x", sha256.Sum256([]byte(canonical)))
	signed := []byte("AWS4" + s.Secret)
	for _, value := range []string{timestamp[:8], region, "s3", "aws4_request", toSign} {
		h := hmac.New(sha256.New, signed)
		io.WriteString(h, value)
		signed = h.Sum(nil)
	}
	req.Header.Set("Authorization", "AWS4-HMAC-SHA256 Credential="+s.Access+"/"+scope+", SignedHeaders="+names+", Signature="+hex.EncodeToString(signed))
}

type archiveObject struct {
	Key  string
	Size int64
	ETag string
}

func (s objectStore) requestArchive(obj archiveObject, query url.Values, body io.Reader, hash string) (*http.Response, error) {
	method := http.MethodGet
	if body != nil {
		method = http.MethodPut
		if obj.Size == 0 {
			body = http.NoBody
		}
	} else {
		hash = fmt.Sprintf("%x", sha256.Sum256(nil))
	}
	key := strings.ReplaceAll(url.QueryEscape(s.Bucket+"/"+obj.Key), "%2F", "/")
	endpoint := strings.TrimSuffix(s.Endpoint, "/") + "/" + strings.ReplaceAll(key, "+", "%20")
	req, err := http.NewRequest(method, endpoint, body)
	if err != nil {
		return nil, errors.New("invalid S3 request")
	}
	req.URL.RawQuery = strings.ReplaceAll(query.Encode(), "+", "%20")
	if method == http.MethodPut {
		req.ContentLength = obj.Size
		req.Header.Set("If-None-Match", "*")
	} else if obj.ETag != "" {
		req.Header.Set("If-Match", obj.ETag)
	}
	s.signArchive(req, hash, time.Now())
	res, err := archiveHTTP.Do(req)
	if err != nil {
		return nil, fmt.Errorf("S3 %s request failed", method)
	}
	if res.StatusCode != http.StatusOK {
		res.Body.Close()
		if method == http.MethodPut && (res.StatusCode == 409 || res.StatusCode == 412) {
			return nil, errors.New("S3 object already exists, refusing to overwrite")
		}
		return nil, fmt.Errorf("S3 %s failed (HTTP %d)", method, res.StatusCode)
	}
	return res, nil
}

func (s objectStore) listArchive(prefix string, visit func(archiveObject) error) error {
	q := url.Values{"list-type": {"2"}, "prefix": {prefix}}
	seen := map[string]bool{}
	for {
		res, err := s.requestArchive(archiveObject{}, q, nil, "")
		if err != nil {
			return err
		}
		var page struct {
			XMLName               xml.Name `xml:"ListBucketResult"`
			Contents              []archiveObject
			IsTruncated           bool
			NextContinuationToken string
		}
		// A page contains at most 1000 keys. Do not buffer the archive itself.
		data, err := io.ReadAll(io.LimitReader(res.Body, 8<<20))
		res.Body.Close()
		if err != nil || xml.Unmarshal(data, &page) != nil {
			return errors.New("invalid S3 list response")
		}
		for _, obj := range page.Contents {
			if err := visit(obj); err != nil {
				return err
			}
		}
		if !page.IsTruncated {
			return nil
		}
		next := page.NextContinuationToken
		if next == "" || seen[next] {
			return errors.New("invalid S3 continuation token")
		}
		seen[next] = true
		q.Set("continuation-token", next)
	}
}

// Single-part plaintext objects in Local have MD5 ETags. Multipart and
// encrypted ETags are opaque, so never use an ETag as the archive SHA-256.
func (s objectStore) readArchive(obj archiveObject, dst io.Writer) (string, error) {
	res, err := s.requestArchive(obj, nil, nil, "")
	if err != nil {
		return "", err
	}
	defer res.Body.Close()
	if obj.ETag != "" && res.Header.Get("ETag") != obj.ETag {
		return "", errors.New("S3 object changed during transfer")
	}
	hash, tag := sha256.New(), md5.New()
	n, err := io.Copy(io.MultiWriter(dst, hash, tag), io.LimitReader(res.Body, obj.Size+1))
	if err != nil || n != obj.Size {
		return "", errors.New("S3 object size mismatch or incomplete transfer")
	}
	etag := strings.Trim(res.Header.Get("ETag"), "\"")
	if len(etag) == md5.Size*2 && res.Header.Get("X-Amz-Server-Side-Encryption") == "" &&
		!strings.EqualFold(etag, hex.EncodeToString(tag.Sum(nil))) {
		return "", errors.New("S3 object digest mismatch")
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}

func archiveDigest(file *os.File, size int64) (string, error) {
	hash := sha256.New()
	n, err := io.Copy(hash, io.NewSectionReader(file, 0, size+1))
	if err != nil || n != size {
		return "", errors.New("archive file size changed or read failed")
	}
	return hex.EncodeToString(hash.Sum(nil)), nil
}

func (s objectStore) download(prefix, dir string) error {
	root, err := s.openArchive(prefix, dir)
	if err != nil {
		return err
	}
	defer root.Close()
	directory, err := root.Open(".")
	if err != nil {
		return err
	}
	_, err = directory.ReadDir(1)
	directory.Close()
	if err != io.EOF {
		return errors.New("expected an empty archive directory")
	}
	count := 0
	err = s.listArchive(prefix, func(obj archiveObject) error {
		name, ok := strings.CutPrefix(obj.Key, prefix)
		if !ok || len(obj.Key) > 1024 || !validArchiveName(name) || obj.Size < 0 || obj.Size > archiveObjectLimit {
			return errors.New("invalid S3 archive entry or object larger than 5 GiB")
		}
		if err := root.MkdirAll(path.Dir(name), 0700); err != nil {
			return err
		}
		file, err := root.OpenFile(name, os.O_CREATE|os.O_EXCL|os.O_RDWR, 0600)
		if err != nil {
			return err
		}
		remote, err := s.readArchive(obj, file)
		if err == nil {
			err = file.Sync()
		}
		if err == nil {
			var local string
			local, err = archiveDigest(file, obj.Size)
			if err == nil && local != remote {
				err = errors.New("downloaded object SHA-256 mismatch")
			}
		}
		err = errors.Join(err, file.Close())
		if err != nil {
			_ = root.Remove(name)
			return err
		}
		count++
		return nil
	})
	if err == nil && count == 0 {
		return errors.New("empty S3 archive")
	}
	return err
}

func (s objectStore) upload(prefix, dir string) error {
	root, err := s.openArchive(prefix, dir)
	if err != nil {
		return err
	}
	defer root.Close()
	// Validate every entry before creating any remote objects. Open through
	// the pinned root again and check file identity before sending bytes.
	files := map[string]fs.FileInfo{}
	err = fs.WalkDir(root.FS(), ".", func(name string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		info, err := d.Info()
		if err != nil {
			return err
		}
		if !validArchiveName(name) || len(prefix)+len(name) > 1024 || !info.Mode().IsRegular() || info.Size() > archiveObjectLimit {
			return errors.New("invalid archive entry or object larger than 5 GiB")
		}
		files[name] = info
		return nil
	})
	if err != nil {
		return err
	}
	if len(files) == 0 {
		return errors.New("empty archive directory")
	}
	if err := s.listArchive(prefix, func(archiveObject) error { return errors.New("S3 destination prefix is not empty") }); err != nil {
		return err
	}
	for name, info := range files {
		if err := s.putArchive(root, prefix, name, info); err != nil {
			return err
		}
	}
	return nil
}

func (s objectStore) putArchive(root *os.Root, prefix, name string, info fs.FileInfo) error {
	file, err := root.OpenFile(name, os.O_RDONLY|syscall.O_NONBLOCK|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return err
	}
	defer file.Close()
	current, err := file.Stat()
	if err != nil || !os.SameFile(current, info) || current.Size() != info.Size() {
		return errors.New("archive file changed during upload")
	}
	hash, err := archiveDigest(file, info.Size())
	if err != nil {
		return err
	}
	obj := archiveObject{Key: prefix + name, Size: info.Size()}
	res, err := s.requestArchive(obj, nil, io.NewSectionReader(file, 0, info.Size()), hash)
	if err != nil {
		return err
	}
	res.Body.Close()
	// Read back the persisted bytes, including when the ETag is opaque.
	check, err := s.readArchive(obj, io.Discard)
	if err != nil {
		return err
	}
	if check != hash {
		return errors.New("uploaded object SHA-256 mismatch")
	}
	return nil
}
