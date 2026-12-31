// Package loopidle tracks client pools that can have a spare, freshly dialed
// connection to the embedded S3 server when Milvus finishes shutting down.
package loopidle

import (
	"net/http"
	"sync"
	"weak"
)

type poolSet map[weak.Pointer[http.Transport]]struct{}

var registry struct {
	sync.Mutex
	byEndpoint map[string]poolSet
}

// Listen is paired with an already-bound TCP listener. A transport must belong
// to this exact endpoint and be constructed after the server takes ownership.
func Listen(endpoint string) func() {
	registry.Lock()
	if registry.byEndpoint == nil {
		registry.byEndpoint = make(map[string]poolSet)
	}
	registry.byEndpoint[endpoint] = make(poolSet)
	registry.Unlock()

	return sync.OnceFunc(func() {
		registry.Lock()
		pools := registry.byEndpoint[endpoint]
		delete(registry.byEndpoint, endpoint)
		registry.Unlock()
		// The client knows which connections are unused. Server-side
		// StateNew alone cannot distinguish a preconnect from a slow header.
		for ref := range pools {
			if tr := ref.Value(); tr != nil {
				tr.CloseIdleConnections()
			}
		}
	})
}

// Track must not keep discarded clients or failed initializations alive.
func Track(endpoint string, tr *http.Transport) {
	if tr == nil {
		return
	}
	registry.Lock()
	defer registry.Unlock()
	if pools := registry.byEndpoint[endpoint]; pools != nil {
		for ref := range pools {
			if ref.Value() == nil {
				delete(pools, ref)
			}
		}
		pools[weak.Make(tr)] = struct{}{}
	}
}
