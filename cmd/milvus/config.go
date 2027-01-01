package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"syscall"
)

const authEnv = "COMMON_SECURITY_AUTHORIZATIONENABLED"

// Preserve an explicit opt-in across bare restarts. An explicitly supplied
// false clears this override. The root password never goes to instance.json.
func requestedAuth() (bool, bool, error) {
	raw, set := os.LookupEnv(authEnv)
	if !set {
		return false, false, nil
	}
	v, err := strconv.ParseBool(raw)
	if err != nil {
		return false, true, fail("invalid_auth", "Invalid %s. Use true or false", authEnv)
	}
	return v, true, nil
}

type instance struct {
	SavedPort   int    `json:"saved_port,omitempty"` // Previous SDK port under a YAML override.
	RequireAuth bool   `json:"require_auth,omitempty"`
	Format      int    `json:"format"`
	Core        string `json:"core"`
	Port        int    `json:"port"`
	S3          int    `json:"s3_port"`
	Access      string `json:"access_key"`
	Secret      string `json:"secret_key"`
	Etcd        int    `json:"etcd_port"`
	Peer        int    `json:"peer_port"`
}

func nonce(size int) string {
	b := make([]byte, size)
	rand.Read(b)
	return hex.EncodeToString(b)
}

func atomicWrite(path string, b []byte) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".writing-")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if _, err = f.Write(b); err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	if err = os.Rename(f.Name(), path); err != nil {
		return err
	}
	dir, err := os.Open(filepath.Dir(path))
	if err != nil {
		return err
	}
	defer dir.Close()
	return dir.Sync()
}
func writeJSON(path string, v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	return atomicWrite(path, append(b, '\n'))
}
func validPort(port int) bool { return port > 0 && port < 65536 }
func address(port int) string { return "http://127.0.0.1:" + strconv.Itoa(port) }

func (a install) loadInstance() (instance, error) {
	var c instance
	file := filepath.Join(a.data, "instance.json")
	raw, err := os.ReadFile(file)
	if err == nil {
		if json.Unmarshal(raw, &c) != nil || c.Format != 1 || c.Core != version ||
			!validPort(c.Port) || (c.SavedPort != 0 && !validPort(c.SavedPort)) || !validPort(c.S3) || !validPort(c.Etcd) || !validPort(c.Peer) ||
			len(c.Access) != 20 || len(c.Secret) != 40 {
			return c, fail("instance_mismatch", "Invalid or incompatible instance metadata, refusing to start %s", file)
		}
	} else if errors.Is(err, os.ErrNotExist) {
		items, e := os.ReadDir(a.data)
		if e != nil {
			return c, e
		}
		if len(items) > 0 {
			return c, fail("missing_metadata", "Existing data has no instance.json, refusing to initialize")
		}
		c = instance{Format: 1, Core: version, Port: 19530, Access: nonce(10), Secret: nonce(20)}
	} else {
		return c, err
	}
	if s := os.Getenv("MILVUS_LOCAL_PORT"); s != "" && s != "auto" {
		port, e := strconv.Atoi(s)
		if e != nil || !validPort(port) {
			return c, fail("invalid_port", "Invalid MILVUS_LOCAL_PORT")
		}
		c.Port = port
	}
	return c, nil
}

// A missing hint must never disable a verified cache. Portable releases
// follow the executable when moved. Only the installer mirror may persist.
func (a install) linguaURL() string {
	source := a.portableModel
	if source == "" {
		path := filepath.Join(a.release, ".lingua-source")
		if st, err := os.Lstat(path); err == nil && st.Mode().IsRegular() && st.Size() <= 64<<10 {
			if data, err := os.ReadFile(path); err == nil && !strings.ContainsRune(string(data), 0) {
				source = strings.TrimSpace(string(data))
			}
		}
		if mirror := os.Getenv("MILVUS_LOCAL_MIRROR_MODEL"); mirror != "" && mirror != source {
			source = mirror
			if err := atomicWrite(path, []byte(mirror+"\n")); err != nil {
				fmt.Fprintln(os.Stderr, "Milvus Local could not save the model mirror. Using it for this run only.")
			}
		}
	}
	if explicit := os.Getenv("MILVUS_LOCAL_LINGUA_URL"); explicit != "" {
		return explicit
	}
	return source
}

func (a install) prepare() (instance, []string, int, error) {
	cfg, err := a.launchSettings("")
	if err != nil {
		return instance{}, nil, 0, err
	}
	if err := a.stageConfig(cfg); err != nil {
		return instance{}, nil, 0, err
	}
	return a.prepareConfig(cfg)
}

// Reserve all addresses together before persisting any of them. The public,
// object and etcd endpoints stay stable over restarts. Other ports are ephemeral.
func (a install) prepareConfig(cfg *launchConfig) (instance, []string, int, error) {
	c := cfg.instance
	var err error
	pw, hasPW := os.LookupEnv("COMMON_SECURITY_DEFAULTROOTPASSWORD")
	var reserved []net.Listener
	defer func() {
		for _, l := range reserved {
			l.Close()
		}
	}()
	var metrics int
	var env []string
	for _, spec := range []struct {
		name string
		port *int
	}{
		{"PROXY_PORT", &c.Port}, {"MINIO_PORT", &c.S3}, {"ETCD_CLIENT", &c.Etcd}, {"ETCD_PEER", &c.Peer},
		{"METRICS_PORT", &metrics}, {"PROXY_INTERNALPORT", new(int)}, {"ROOTCOORD_PORT", new(int)},
		{"QUERYNODE_PORT", new(int)}, {"DATANODE_PORT", new(int)}, {"STREAMINGNODE_PORT", new(int)},
	} {
		var l net.Listener
		var e error
		if spec.name == "PROXY_PORT" && c.internalPort(c.Port) {
			e = syscall.EADDRINUSE
		} else {
			l, e = net.Listen("tcp4", "127.0.0.1:"+strconv.Itoa(*spec.port))
		}
		if spec.name == "PROXY_PORT" && os.Getenv("MILVUS_LOCAL_PORT") == "auto" && errors.Is(e, syscall.EADDRINUSE) {
			// Keep any accidentally selected internal port reserved so the OS
			// cannot offer it again. Release these probes before binding S3/etcd.
			l, e = c.alternateProxy()
		}
		if e != nil {
			if spec.name == "PROXY_PORT" && errors.Is(e, syscall.EADDRINUSE) {
				return c, nil, 0, fail("port_unavailable", "Milvus port %d is in use. To select a free port, run\n%s", *spec.port, a.portRetry(cfg))
			}
			return c, nil, 0, fail("port_unavailable", "%s port %d unavailable (%v)", spec.name, *spec.port, e)
		}
		reserved = append(reserved, l)
		*spec.port = l.Addr().(*net.TCPAddr).Port
		if !strings.HasPrefix(spec.name, "ETCD_") {
			env = append(env, spec.name+"="+strconv.Itoa(*spec.port))
		}
	}
	if err = writeJSON(filepath.Join(a.data, "instance.json"), &c); err != nil {
		return c, nil, 0, err
	}
	for _, dir := range []string{"tmp", "objects", "local", "etcd"} {
		if err = os.MkdirAll(filepath.Join(a.data, dir), 0700); err != nil {
			return c, nil, 0, err
		}
	}
	// Keep the engine's YAML unchanged. All instance-specific paths and credentials
	// are provided in the private child environment and never printed by the CLI.
	embed := fmt.Sprintf(`name: default
listen-client-urls: http://127.0.0.1:%[1]d
advertise-client-urls: http://127.0.0.1:%[1]d
listen-peer-urls: http://127.0.0.1:%[2]d
initial-advertise-peer-urls: http://127.0.0.1:%[2]d
initial-cluster: default=http://127.0.0.1:%[2]d
# Single-member election. Keep the ten-heartbeat window and fsync.
heartbeat-interval: 50
election-timeout: 500
quota-backend-bytes: 4294967296
auto-compaction-mode: revision
auto-compaction-retention: '1000'
snapshot-count: 10000
`, c.Etcd, c.Peer)
	if err = atomicWrite(filepath.Join(a.run, "embed.yaml"), []byte(embed)); err != nil {
		return c, nil, 0, err
	}
	// Milvus sizes native pools from GOMAXPROCS. Keep Local small even on a
	// large host, and respect a smaller affinity mask or Go scheduler budget.
	parallelism := min(3, runtime.NumCPU(), runtime.GOMAXPROCS(0))
	env = append(env,
		"HOME="+a.data, "TMPDIR="+a.data+"/tmp", "PATH=/usr/bin:/bin", "LANG=C.UTF-8", "TZ=UTC",
		"MILVUSCONF="+cfg.dir, "MILVUS_RUN_DIR="+a.run, "DEPLOY_MODE=STANDALONE",
		"ETCD_USE_EMBED=true", "ETCD_CONFIG_PATH="+a.run+"/embed.yaml", "ETCD_DATA_DIR="+a.data+"/etcd",
		"ETCD_ENDPOINTS=127.0.0.1:"+strconv.Itoa(c.Etcd), "ETCD_LOG_LEVEL=warn", "MILVUS_IP=127.0.0.1",
		"COMMON_STORAGETYPE=remote", "MQ_TYPE=woodpecker", "WOODPECKER_STORAGE_TYPE=minio",
		// The embedded S3 writer uses the object-store timer. Keep durable ACKs
		// and coalesce bursts, without waiting 200 ms for individual appends.
		"WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXINTERVAL=3ms",
		// Preallocated slots per log, not rows. Apply backpressure before
		// assigning IDs and keep the writer window larger than the queue.
		"WOODPECKER_CLIENT_SEGMENTAPPEND_QUEUESIZE=1024",
		"WOODPECKER_LOGSTORE_SEGMENTSYNCPOLICY_MAXENTRIES=2048",
		// Recent messages for tailing readers. Lagging readers catch up from WAL.
		"STREAMING_WALWRITEAHEADBUFFER_CAPACITY=16m",
		// AWS C++ constructs its default client configuration before it
		// receives the embedded endpoint. Give this private engine the
		// local region up front so it doesn't probe EC2 for one.
		"AWS_DEFAULT_REGION=us-east-1",
		"MINIO_ADDRESS=127.0.0.1", "MINIO_REGION=us-east-1", "MINIO_ACCESSKEYID="+c.Access,
		"MINIO_SECRETACCESSKEY="+c.Secret, "MINIO_BUCKETNAME=milvus-local", "MILVUS_LOCAL_OBJECTS="+a.data+"/objects",
		"LOCALSTORAGE_PATH="+a.data+"/local", "ROCKSMQ_PATH="+a.data+"/rdb_data", "PROXY_ACCESSLOG_LOCALPATH="+a.root+"/logs/access",
		"LOG_LEVEL="+cfg.level, "OPENSSL_MODULES="+a.openSSLDir(),
		"OPENBLAS_NUM_THREADS=1", "GOMAXPROCS="+strconv.Itoa(parallelism), "OMP_NUM_THREADS="+strconv.Itoa(min(2, parallelism)),
		// This process has a private, single-member etcd and a single
		// QueryNode. Check for a receiver immediately on shutdown. Upstream
		// still waits on failed lookups and drains in-flight requests.
		"QUERYNODE_MIGRATEDATATIMEOUT=0s",
		// Both DataNode and QueryNode initialize the same Knowhere build pool.
		"COMMON_BUILDINDEXTHREADPOOLRATIO=1", "QUERYNODE_SEGCORE_INTERIMINDEX_BUILDPARALLELRATE=1",
		// Cap adaptive GC growth for short workloads and return unused native pages sooner.
		"COMMON_GCHELPER_MAXIMUMGOGC=30", "GOGC=30",
		"MALLOC_CONF=narenas:2,background_thread:true,dirty_decay_ms:400,muzzy_decay_ms:400",
	)
	if cfg.authExplicit || c.RequireAuth {
		env = append(env, authEnv+"="+strconv.FormatBool(c.RequireAuth))
	}
	if !cfg.authExplicit && cfg.authEnabled {
		// Check YAML authentication on this launch without saving an environment opt-in.
		c.RequireAuth = true
	}
	if hasPW {
		env = append(env, "COMMON_SECURITY_DEFAULTROOTPASSWORD="+pw)
	}
	if externalLingua {
		env = append(env, "MILVUS_LOCAL_MODEL_DIR="+filepath.Join(a.root, "models"), "MILVUS_LOCAL_LINGUA_URL="+a.linguaURL())
	}
	return c, env, metrics, nil
}
