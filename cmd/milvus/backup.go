package main

import (
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"syscall"
	"time"
)

type settings = map[string]any
type deployment struct {
	grpc, storage  settings
	objects        objectStore
	metrics, api   string
	user, password string
}

func endpoint(raw string, port int) (*url.URL, int, error) {
	u, err := url.Parse(raw)
	if err != nil || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.ForceQuery || u.Fragment != "" ||
		(u.Path != "" && u.Path != "/") || !(u.Scheme == "https" || u.Scheme == "http" && (u.Hostname() == "localhost" || net.ParseIP(u.Hostname()).IsLoopback())) {
		return nil, 0, fail("usage", "Expected an HTTPS endpoint or loopback HTTP URL, without credentials or a path")
	}
	if u.Port() != "" {
		port, err = strconv.Atoi(u.Port())
	} else if u.Scheme == "https" {
		port = 443
	}
	if err != nil || port < 1 || port > 65535 {
		return nil, 0, fail("usage", "Invalid endpoint port")
	}
	return u, port, nil
}

func newDeployment(uri string, s objectStore, root string) (deployment, error) {
	var d deployment
	mv, port, err := endpoint(uri, 19530)
	if err != nil {
		return d, err
	}
	store, sp, err := endpoint(s.Endpoint, 80)
	if err != nil {
		return d, err
	}
	if !validArchiveName(root) || !validArchiveName(s.Bucket) || strings.Contains(s.Bucket, "/") || s.Access == "" || s.Secret == "" || strings.ContainsAny(s.Access+s.Region, " /,\r\n\t") {
		return d, fail("usage", "Provide --bucket, a valid --root, TARGET_S3_ACCESS_KEY and TARGET_S3_SECRET_KEY")
	}
	tls := "disabled"
	if mv.Scheme == "https" {
		tls = "server"
	}
	d.grpc = settings{"address": mv.Hostname(), "port": port, "tlsMode": tls}
	d.api = mv.Scheme + "://" + net.JoinHostPort(mv.Hostname(), strconv.Itoa(port))
	d.objects = s
	d.storage = settings{"provider": "minio", "address": store.Hostname(), "port": sp, "region": s.Region, "useSSL": store.Scheme == "https", "bucketName": s.Bucket, "rootPath": root,
		"auth": settings{"type": "static", "accessKeyID": s.Access, "secretAccessKey": s.Secret}}
	return d, nil
}
func (a install) localDeployment() (deployment, error) {
	p, err := a.owner()
	if err != nil {
		return deployment{}, err
	}
	if p == nil || p.probe(!p.Ready) != nil {
		return deployment{}, fail("not_running", "Start Milvus Local with 'milvus' first")
	}
	raw, err := os.ReadFile(filepath.Join(a.data, "instance.json"))
	var c instance
	if err != nil || json.Unmarshal(raw, &c) != nil || c.Port != p.Port || c.Core != version || c.S3 <= 0 {
		return deployment{}, fail("instance", "Invalid Local instance settings")
	}
	d, err := newDeployment(address(p.Port), objectStore{address(c.S3), "milvus-local", "us-east-1", c.Access, c.Secret}, "files")
	d.metrics = address(p.Metrics)
	return d, err
}

func (d deployment) config(dir, stage string, creating bool) settings {
	store := settings{"provider": "local", "rootPath": dir}
	if stage != "" {
		store = settings{}
		for k, v := range d.storage {
			store[k] = v
		}
		store["rootPath"] = stage
	}
	cfg := settings{
		"configVersion": "v2",
		"backup":        settings{"storage": store, "pauseGC": creating},
		"restore":       settings{"concurrency": settings{"collections": 1}},
		"transfer":      settings{"mode": "auto", "concurrency": 4},
		"log":           settings{"level": "warn", "console": true, "file": settings{"path": ""}},
	}
	if d.grpc != nil {
		mv := settings{"grpc": d.grpc, "storage": d.storage}
		if d.metrics != "" {
			mv["management"] = settings{"endpoint": d.metrics}
		}
		if d.user != "" {
			mv["user"] = d.user
			mv["password"] = d.password
		}
		cfg["milvus"] = mv
	}
	return cfg
}

type backupRunner struct{ path, work string }

var jobLine = regexp.MustCompile(`(?m)^migration job id: ([a-zA-Z0-9_./:-]+)\.[ \t]*$`)

// Never pass Local/target secrets on the command line, inherit unrelated
// cloud credentials, or echo the upstream CLI logs (which may contain keys).
func (b backupRunner) run(cfg settings, args ...string) (string, error) {
	config := filepath.Join(b.work, "backup.yaml")
	if err := writeJSON(config, cfg); err != nil {
		return "", err
	}
	cmd := exec.Command(b.path, append([]string{"--config", config}, args...)...)
	cmd.Dir = b.work
	cmd.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGTERM}
	cmd.Env = []string{"HOME=" + b.work, "TMPDIR=" + b.work, "PATH=/usr/bin:/bin", "GOMAXPROCS=2"}
	if args[0] == "migrate" {
		cmd.Env = append(cmd.Env, "ZILLIZ_CLOUD_API_KEY="+os.Getenv("ZILLIZ_CLOUD_API_KEY"))
	}
	if ca := os.Getenv("SSL_CERT_FILE"); ca != "" {
		cmd.Env = append(cmd.Env, "SSL_CERT_FILE="+ca)
	}
	log, err := os.Create(filepath.Join(b.work, "output.log"))
	if err != nil {
		return "", err
	}
	defer log.Close()
	cmd.Stdout = log
	cmd.Stderr = log
	err = cmd.Run()
	n, _ := log.Seek(0, io.SeekEnd)
	tail, _ := io.ReadAll(io.NewSectionReader(log, max(0, n-16384), 16384))
	if err != nil {
		hint := "check version, storage settings and available space"
		for _, pair := range [][2]string{{"already exist", "target already exists, choose a new --suffix"}, {"connection refused", "check endpoint and port forwarding"}, {"permission denied", "check access permissions"}, {"accessdenied", "check storage permissions"}, {"deadline exceeded", "operation timed out, check target state before retrying"}, {"no collection", "no matching collections"}, {"unauthenticated", "check authentication"}} {
			if strings.Contains(strings.ToLower(string(tail)), pair[0]) {
				hint = pair[1]
				break
			}
		}
		return "", fail("backup_tool", "Milvus Backup %s failed (%v), %s", args[0], err, hint)
	}
	if args[0] == "migrate" {
		if m := jobLine.FindSubmatch(tail); m != nil {
			return string(m[1]), nil
		}
		return "", fail("cloud_job", "No job ID returned, check Zilliz Cloud before retrying")
	}
	return "", nil
}

func (b backupRunner) create(d deployment, dir, format, filter string) (receipt, error) {
	name := "local_" + nonce(12)
	r := receipt{Name: name, Original: name, Format: format}
	stage := ""
	if format == "snapshot" {
		stage = "backup"
	}
	cfg := d.config(dir, stage, true)
	args := []string{"create", "-n", name, "--format", format}
	if filter != "" {
		args = append(args, "--filter", filter)
	}
	if _, err := b.run(cfg, args...); err != nil {
		return r, err
	}
	if format == "snapshot" {
		dest := filepath.Join(dir, name)
		if err := os.Mkdir(dest, 0700); err != nil {
			return r, err
		}
		if err := d.objects.download(stage+"/"+name+"/", dest); err != nil {
			return r, fmt.Errorf("export snapshot: %w", err)
		}
	} else {
		// A merged L0 delta log is rejected by 3.0.8 import. Keep the raw
		// export too, and restore the official l0compact output by default.
		r.Name += "_folded"
		if _, err := b.run(cfg, "l0compact", "-n", name, "-o", r.Name); err != nil {
			return r, err
		}
	}
	if _, err := b.run(d.config(dir, "", false), "get", "-n", r.Name); err != nil {
		return r, err
	}
	err := r.check(dir, true)
	return r, err
}

// The standalone proxy can list an empty database before its streaming node
// owns the DML channels. During this window RestoreExternalSnapshot can time
// out creating the collection, yet create it later without indexes. Only
// repeat this read-only probe. Never resubmit a restore on ambiguous failure.
func (d deployment) hasCollections() (bool, error) {
	req, err := http.NewRequest(http.MethodPost, d.api+"/v2/vectordb/collections/list", strings.NewReader("{}"))
	if err != nil {
		return false, err
	}
	req.Header.Set("Content-Type", "application/json")
	if d.user != "" {
		req.Header.Set("Authorization", "Bearer "+d.user+":"+d.password)
	}
	res, err := httpClient.Do(req)
	if err != nil {
		return false, fail("target_unavailable", "Cannot reach the target Milvus REST API at --uri")
	}
	defer res.Body.Close()
	var data struct {
		Code *int
		Data []string
	}
	if res.StatusCode != http.StatusOK || json.NewDecoder(io.LimitReader(res.Body, 4<<20)).Decode(&data) != nil || data.Code == nil || *data.Code != 0 {
		return false, fail("target_unavailable", "Cannot list target collections, check --uri and Milvus credentials")
	}
	return len(data.Data) > 0, nil
}

func (b backupRunner) restore(d deployment, dir string, r receipt, strategy, suffix, stage string) error {
	if r.Format == "snapshot" {
		populated, err := d.hasCollections()
		if err != nil {
			return err
		}
		// Count the actual upload time toward the cold-start grace period.
		readyAfter := time.Now().Add(15 * time.Second)
		if err := d.objects.upload(stage+"/"+r.Name+"/", filepath.Join(dir, r.Name)); err != nil {
			return fmt.Errorf("stage snapshot: %w", err)
		}
		if !populated && strategy == "restore_snap" {
			time.Sleep(time.Until(readyAfter))
			if _, err := d.hasCollections(); err != nil {
				return err
			}
		}
	}
	args := []string{"restore", "-n", r.Name, "--strategy", strategy}
	if suffix != "" {
		args = append(args, "--suffix", suffix)
	}
	if strategy != "restore_snap" {
		args = append(args, "--rebuild_index")
	}
	if strategy == "import_snap" {
		args = append(args, "--snapshot_source", "own_bucket")
	}
	_, err := b.run(d.config(dir, stage, false), args...)
	return err
}
