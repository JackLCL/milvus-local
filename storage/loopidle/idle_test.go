package loopidle

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestReleaseSpareDialPreservesActiveHTTP(t *testing.T) {
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	await := func(ch <-chan struct{}, step string) {
		t.Helper()
		select {
		case <-ch:
		case <-ctx.Done():
			t.Fatalf("timed out waiting for %s", step)
		}
	}
	first := make(chan struct{})
	second := make(chan struct{})
	releaseFirst := make(chan struct{})
	releaseSecond := make(chan struct{})
	server := httptest.NewUnstartedServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		entered, allowed := first, releaseFirst
		if req.URL.Path == "/second" {
			entered, allowed = second, releaseSecond
		}
		close(entered)
		select {
		case <-allowed:
			fmt.Fprint(w, req.URL.Path)
		case <-ctx.Done():
		}
	}))
	spare := make(chan struct{})
	closed := make(chan struct{})
	var dials atomic.Int32
	var accepts atomic.Int32
	var spareConn net.Conn
	var connMu sync.Mutex
	server.Config.ConnState = func(c net.Conn, state http.ConnState) {
		connMu.Lock()
		defer connMu.Unlock()
		if state == http.StateNew && accepts.Add(1) == 2 {
			spareConn = c
			close(spare)
		}
		if state == http.StateClosed && c == spareConn {
			close(closed)
		}
	}
	server.Start()
	defer server.Close()
	defer cancel()
	address := server.Listener.Addr().String()
	drain := Listen(address)
	defer drain()
	dialing := make(chan struct{})
	completeDial := make(chan struct{})
	tr := &http.Transport{DialContext: func(parent context.Context, network, addr string) (net.Conn, error) {
		if dials.Add(1) == 2 {
			close(dialing)
			select {
			case <-completeDial:
			case <-ctx.Done():
				return nil, ctx.Err()
			}
		}
		return (&net.Dialer{}).DialContext(parent, network, addr)
	}}
	defer tr.CloseIdleConnections()
	Track(address, tr)
	Track(address, tr)
	client := &http.Client{Transport: tr}
	get := func(path string, out chan<- error) {
		req, err := http.NewRequestWithContext(ctx, "GET", server.URL+path, nil)
		if err != nil {
			out <- err
			return
		}
		resp, err := client.Do(req)
		if err == nil {
			var b []byte
			b, err = io.ReadAll(resp.Body)
			resp.Body.Close()
			if err == nil && string(b) != path {
				err = fmt.Errorf("response body %q, want %q", b, path)
			}
		}
		out <- err
	}
	result := make(chan error, 2)
	go get("/first", result)
	await(first, "first request")
	go get("/second", result)
	await(dialing, "second dial")
	// Release an existing connection first. This lets the second request
	// reuse it while a concurrent dial creates a never-used connection.
	close(releaseFirst)
	if err := <-result; err != nil {
		t.Fatal(err)
	}
	await(second, "reuse")
	close(completeDial)
	await(spare, "spare connection")
	// ConnState on the server may race the client's idle-pool insertion.
	// net/http also retires outstanding dial results on CloseIdleConnections.
	drain()
	await(closed, "idle connection to close")
	close(releaseSecond)
	if err := <-result; err != nil {
		t.Fatal("interrupted an active request:", err)
	}
	if dials.Load() != 2 || accepts.Load() != 2 {
		t.Fatal("unexpected reconnection", dials.Load(), accepts.Load())
	}
}

func TestLocalRegistrationIsScoped(t *testing.T) {
	tr := &http.Transport{}
	defer tr.CloseIdleConnections()
	const address = "127.0.0.1:23457"
	drain := Listen(address)
	Track("127.0.0.1:23458", tr)
	Track(address, nil)
	if len(registry.byEndpoint[address]) != 0 {
		t.Fatal("tracked a foreign or absent transport")
	}
	var wg sync.WaitGroup
	for range 20 {
		wg.Go(func() { Track(address, tr) })
		wg.Go(drain)
	}
	wg.Wait()
	if _, ok := registry.byEndpoint[address]; ok {
		t.Fatal("closed pool retained")
	}
}
