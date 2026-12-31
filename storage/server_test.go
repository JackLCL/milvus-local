package storage

import (
	"encoding/xml"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/minio/minio-go/v7/pkg/signer"
)

const base = "/milvus-local"
const access = "localtest"
const secret = "test-generated-secret"

func reserve(t *testing.T) net.Listener {
	t.Helper()
	ln, err := net.Listen("tcp4", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("MINIO_PORT", strconv.Itoa(ln.Addr().(*net.TCPAddr).Port))
	return ln
}

func setup(t *testing.T) {
	t.Helper()
	t.Setenv("MINIO_ADDRESS", "127.0.0.1")
	t.Setenv("MINIO_ACCESSKEYID", access)
	t.Setenv("MINIO_SECRETACCESSKEY", secret)
	t.Setenv("MINIO_BUCKETNAME", "milvus-local")
	t.Setenv("MINIO_REGION", "us-east-1")
	t.Setenv("MILVUS_LOCAL_OBJECTS", t.TempDir()+"/objects")
	_ = reserve(t).Close()
}

func startTest(t *testing.T) *Server {
	t.Helper()
	s, err := Start()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if err := s.Close(); err != nil {
			t.Error(err)
		}
	})
	return s
}

type response struct {
	status  int
	content string
	etag    string
}

func request(t *testing.T, method, path, payload, key string, headers ...string) response {
	t.Helper()
	u := "http://127.0.0.1:" + os.Getenv("MINIO_PORT") + path
	req, err := http.NewRequest(method, u, strings.NewReader(payload))
	if err != nil {
		t.Error(err)
		return response{}
	}
	for i := 0; i < len(headers); i += 2 {
		req.Header.Set(headers[i], headers[i+1])
	}
	req.Header.Set("X-Amz-Content-Sha256", "UNSIGNED-PAYLOAD")
	req = signer.SignV4(*req, access, key, "", "us-east-1")
	c := http.Client{Timeout: 10 * time.Second}
	res, err := c.Do(req)
	if err != nil {
		t.Error(err)
		return response{}
	}
	defer res.Body.Close()
	data, err := io.ReadAll(res.Body)
	if err != nil {
		t.Error(err)
		return response{}
	}
	return response{res.StatusCode, string(data), res.Header.Get("ETag")}
}

func (r response) want(t *testing.T, code int) response {
	t.Helper()
	if r.status != code {
		t.Fatalf("status %d, want %d, body %.350s", r.status, code, r.content)
	}
	return r
}

func TestPrivateServer(t *testing.T) {
	setup(t)
	for key, value := range map[string]string{
		"MINIO_ADDRESS":         "0.0.0.0",
		"MINIO_PORT":            "0",
		"MINIO_BUCKETNAME":      "",
		"MINIO_ACCESSKEYID":     "",
		"MINIO_SECRETACCESSKEY": "",
		"MILVUS_LOCAL_OBJECTS":  "../wrong",
	} {
		t.Run(key, func(t *testing.T) {
			t.Setenv(key, value)
			if s, err := Start(); err == nil {
				_ = s.Close()
				t.Fatal("accepted invalid configuration")
			}
		})
	}
	ln := reserve(t)
	if s, err := Start(); err == nil {
		_ = s.Close()
		t.Fatal("accepted occupied port")
	}
	_ = ln.Close()
	s := startTest(t)
	path := base + "/files/key"
	request(t, "PUT", path, "NO", "").want(t, 403)
	request(t, "PUT", path, "NO", "wrong").want(t, 403)
	request(t, "GET", path, "", secret).want(t, 404)
	_ = reserve(t).Close()
	if other, err := Start(); err == nil {
		_ = other.Close()
		t.Fatal("second writer to same directory")
	}
	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	startTest(t)
}

func TestConditionalPersistence(t *testing.T) {
	setup(t)
	s := startTest(t)
	path := base + "/files/wal"
	var wg sync.WaitGroup
	results := make([]response, 16)
	for i := range results {
		wg.Go(func() { results[i] = request(t, "PUT", path, "first", secret, "If-None-Match", "*") })
	}
	wg.Wait()
	wins := 0
	var etag string
	for _, r := range results {
		switch r.status {
		case 200:
			wins++
			etag = r.etag
		case 412:
		default:
			t.Fatalf("unexpected response %v", r)
		}
	}
	if wins != 1 || etag == "" {
		t.Fatalf("wins %d ETag %q", wins, etag)
	}
	request(t, "PUT", path, "durable", secret, "If-Match", etag).want(t, 200)
	request(t, "PUT", path, "bad", secret, "If-Match", etag).want(t, 412)
	if err := s.Close(); err != nil {
		t.Fatal(err)
	}
	startTest(t)
	if r := request(t, "GET", path, "", secret).want(t, 200); r.content != "durable" {
		t.Fatal(r)
	}
	if r := request(t, "GET", path, "", secret, "Range", "bytes=0-2").want(t, 206); r.content != "dur" {
		t.Fatal(r)
	}
	list := request(t, "GET", base+"?list-type=2&prefix=files/", "", secret).want(t, 200)
	var page struct {
		Contents []struct {
			LastModified time.Time
			Key          string
		}
	}
	if err := xml.Unmarshal([]byte(list.content), &page); err != nil {
		t.Fatal(err)
	}
	if len(page.Contents) != 1 || page.Contents[0].Key != "files/wal" ||
		page.Contents[0].LastModified.IsZero() || page.Contents[0].LastModified.Nanosecond()%1_000_000 != 0 {
		t.Fatal(list)
	}
}

func TestCopyPartRequiresMatchingSource(t *testing.T) {
	setup(t)
	startTest(t)
	source, dest := base+"/files/segment", "/other-bucket/destination"
	request(t, "PUT", "/other-bucket", "", secret).want(t, 200)
	old := request(t, "PUT", source, "old", secret).want(t, 200)
	current := request(t, "PUT", source, "updated", secret).want(t, 200)
	init := request(t, "POST", dest+"?uploads", "", secret).want(t, 200)
	var upload struct {
		ID string `xml:"UploadId"`
	}
	if err := xml.Unmarshal([]byte(init.content), &upload); err != nil || upload.ID == "" {
		t.Fatal(init)
	}
	copyPart := func(etag string) response {
		return request(t, "PUT", dest+"?partNumber=1&uploadId="+url.QueryEscape(upload.ID), "", secret,
			"X-Amz-Copy-Source", source, "X-Amz-Copy-Source-If-Match", etag,
			"X-Amz-Copy-Source-Range", "bytes=1-3")
	}
	copyPart(old.etag).want(t, 412)
	part := copyPart(current.etag).want(t, 200)
	var copied struct{ ETag string }
	if err := xml.Unmarshal([]byte(part.content), &copied); err != nil || copied.ETag == "" {
		t.Fatal(part)
	}
	body := "<CompleteMultipartUpload><Part><PartNumber>1</PartNumber><ETag>" + copied.ETag + "</ETag></Part></CompleteMultipartUpload>"
	request(t, "POST", dest+"?uploadId="+url.QueryEscape(upload.ID), body, secret).want(t, 200)
	if r := request(t, "GET", dest, "", secret).want(t, 200); r.content != "pda" {
		t.Fatal(r)
	}
}

func TestReopenAfterUncleanExit(t *testing.T) {
	const worker = "LOCAL_STORAGE_CRASH_TEST_WORKER"
	const path = base + "/files/unflushed"
	if os.Getenv(worker) == "1" {
		startTest(t)
		request(t, "PUT", path, "acknowledged", secret).want(t, 200)
		// Simulate process loss with no graceful shutdown or deferred cleanup.
		os.Exit(37)
	}
	setup(t)
	cmd := exec.Command(os.Args[0], "-test.run=^TestReopenAfterUncleanExit$")
	cmd.Env = append(os.Environ(), worker+"=1")
	msg, err := cmd.CombinedOutput()
	if err == nil || cmd.ProcessState == nil || cmd.ProcessState.ExitCode() != 37 {
		t.Fatalf("child %v %s", err, msg)
	}
	startTest(t)
	if r := request(t, "GET", path, "", secret).want(t, 200); r.content != "acknowledged" {
		t.Fatal(r)
	}
}

func TestLiteralObjectKeys(t *testing.T) {
	setup(t)
	startTest(t)
	// An S3 key is not a host path. A prefix and its descendants can
	// simultaneously hold data without colliding or following symlinks.
	keys := []string{"x", "x/y", "x//y", "a/../x"}
	for _, k := range keys {
		request(t, "PUT", base+"/"+k, k, secret).want(t, 200)
	}
	for _, k := range keys {
		if r := request(t, "GET", base+"/"+k, "", secret).want(t, 200); r.content != k {
			t.Fatal(r)
		}
	}
	request(t, "DELETE", base+"/x", "", secret).want(t, 204)
	request(t, "GET", base+"/x", "", secret).want(t, 404)
	if r := request(t, "GET", base+"/x/y", "", secret).want(t, 200); r.content != "x/y" {
		t.Fatal(r)
	}
}

func TestDirectoryRules(t *testing.T) {
	setup(t)
	dir := t.TempDir()
	if err := os.Chmod(dir, 0755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("MILVUS_LOCAL_OBJECTS", dir)
	if s, err := Start(); err == nil {
		_ = s.Close()
		t.Fatal("accepted shared data directory")
	}
	if err := os.Chmod(dir, 0700); err != nil {
		t.Fatal(err)
	}
	link := t.TempDir() + "/objects"
	if err := os.Symlink(dir, link); err != nil {
		t.Fatal(err)
	}
	t.Setenv("MILVUS_LOCAL_OBJECTS", link)
	if s, err := Start(); err == nil {
		_ = s.Close()
		t.Fatal("accepted symlink")
	}
}
