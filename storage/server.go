// Package storage owns Milvus Local's single-node S3 endpoint. Its lifetime
// encloses milvus.Main so the WAL can finish writing during shutdown.
package storage

import (
	"context"
	"errors"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"sync"
	"syscall"
	"time"

	"github.com/go-faster/fs"
	"github.com/go-faster/fs/auth"
	"github.com/go-faster/fs/engine"
	"github.com/go-faster/fs/server"
	"github.com/milvus-io/milvus/cmd/local/storage/loopidle"
)

// A configuration failure here is a local launcher error, never a Milvus RPC.
type configurationError string

func (e configurationError) Error() string { return "embedded S3: " + string(e) }

// Server is owned and closed by the Local entry point.
type Server struct {
	http      *http.Server
	store     *engine.Engine
	dir       *os.File
	stopGC    context.CancelFunc
	gcDone    chan struct{}
	idleDone  func()
	served    chan error
	closeOnce sync.Once
	closeErr  error
}

// Start reads the same endpoint and credentials supplied to Milvus, binds only
// loopback, and creates the bucket before the database opens its WAL.
func Start() (*Server, error) {
	host := os.Getenv("MINIO_ADDRESS")
	port := os.Getenv("MINIO_PORT")
	id := os.Getenv("MINIO_ACCESSKEYID")
	secret := os.Getenv("MINIO_SECRETACCESSKEY")
	bucket := os.Getenv("MINIO_BUCKETNAME")
	dir := os.Getenv("MILVUS_LOCAL_OBJECTS")
	if host != "127.0.0.1" {
		return nil, configurationError("MINIO_ADDRESS must be 127.0.0.1")
	}
	if n, err := strconv.ParseUint(port, 10, 16); err != nil || n == 0 {
		return nil, configurationError("invalid MINIO_PORT")
	}
	if id == "" || secret == "" || bucket == "" {
		return nil, configurationError("missing credentials or bucket name")
	}
	if !filepath.IsAbs(dir) || filepath.Clean(dir) == "/" {
		return nil, configurationError("expected a dedicated absolute object directory")
	}

	// There is one principal per Local instance. Allow multiple buckets so
	// native multipart copies, exports and imports can cross bucket boundaries.
	accounts, err := auth.NewStore(auth.Config{Keys: []auth.Key{{
		AccessKey: id, SecretKey: secret,
		Grants: []auth.Grant{{Pattern: "*", Permission: auth.Admin}},
	}}})
	if err != nil {
		return nil, err
	}

	ln, err := net.Listen("tcp4", net.JoinHostPort(host, port))
	if err != nil {
		return nil, err
	}
	s, err := start(ln, dir, bucket, accounts)
	if err != nil {
		_ = ln.Close()
	}
	return s, err
}

func start(ln net.Listener, dir, bucket string, accounts *auth.Store) (*Server, error) {
	if err := os.MkdirAll(dir, 0700); err != nil {
		return nil, err
	}
	info, err := os.Lstat(dir)
	if err != nil {
		return nil, err
	}
	if !info.IsDir() || info.Mode().Perm()&0077 != 0 {
		return nil, configurationError("object directory must be private (0700) and not a symlink")
	}
	lock, err := os.Open(dir)
	if err != nil {
		return nil, err
	}
	// Take a nonblocking process lock before opening bbolt and before
	// constructing or reopening the underlying one-node membership.
	if err := syscall.Flock(int(lock.Fd()), syscall.LOCK_NB|syscall.LOCK_EX); err != nil {
		_ = lock.Close()
		return nil, err
	}
	store, err := engine.Open(dir, engine.Options{})
	if err != nil {
		_ = lock.Close()
		return nil, err
	}
	srv, err := server.New(server.Config{Storage: store, Auth: accounts, Region: os.Getenv("MINIO_REGION")})
	if err == nil {
		err = store.CreateBucket(context.Background(), bucket)
		if errors.Is(err, fs.ErrBucketAlreadyExists) {
			err = nil
		}
	}
	if err != nil {
		_ = store.Close()
		_ = lock.Close()
		return nil, err
	}
	ctx, cancel := context.WithCancel(context.Background())
	s := &Server{
		http: srv.HTTPServer(), store: store, dir: lock, stopGC: cancel,
		gcDone: make(chan struct{}), idleDone: loopidle.Listen(ln.Addr().String()), served: make(chan error, 1),
	}
	go func() {
		defer close(s.gcDone)
		store.Run(ctx, engine.RunConfig{})
	}()
	go func() { s.served <- s.http.Serve(ln) }()
	return s, nil
}

// Close drains active requests before closing metadata and releasing the lock.
func (s *Server) Close() error {
	s.closeOnce.Do(func() {
		ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		s.stopGC()
		// After the engine drains, drop spare client connections before the
		// server waits for requests. Active uploads retain their normal grace.
		s.idleDone()
		err := s.http.Shutdown(ctx)
		if err != nil {
			_ = s.http.Close()
		}
		if serveErr := <-s.served; !errors.Is(serveErr, http.ErrServerClosed) {
			err = errors.Join(err, serveErr)
		}
		<-s.gcDone
		s.closeErr = errors.Join(err, s.store.Close(), s.dir.Close())
	})
	return s.closeErr
}
