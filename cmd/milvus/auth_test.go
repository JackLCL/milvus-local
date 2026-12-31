package main

import (
	"bytes"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestAuthenticationBoundary(t *testing.T) {
	a := fixture(t)
	t.Setenv("MILVUS_LOCAL_PORT", "auto")
	t.Setenv(authEnv, "not-a-boolean")
	if _, _, _, err := a.prepare(); err == nil {
		t.Fatal("invalid boolean accepted")
	}
	if _, err := os.Stat(filepath.Join(a.data, "instance.json")); !os.IsNotExist(err) {
		t.Fatal("invalid flag wrote metadata")
	}
	t.Setenv(authEnv, "true")
	t.Setenv("COMMON_SECURITY_DEFAULTROOTPASSWORD", "temporary-password-only")
	t.Setenv("UNRELATED_SECRET", "ignore")
	instance, env, _, err := a.prepare()
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]string{}
	for _, item := range env {
		k, v, _ := strings.Cut(item, "=")
		seen[k] = v
	}
	if !instance.RequireAuth || seen[authEnv] != "true" || seen["COMMON_SECURITY_DEFAULTROOTPASSWORD"] != "temporary-password-only" || seen["UNRELATED_SECRET"] != "" {
		t.Fatal("engine environment")
	}
	meta, err := os.ReadFile(filepath.Join(a.data, "instance.json"))
	if err != nil || strings.Contains(string(meta), "temporary-password-only") {
		t.Fatal("credential persistence")
	}
	os.Unsetenv(authEnv)
	os.Unsetenv("COMMON_SECURITY_DEFAULTROOTPASSWORD")
	if next, _, _, err := a.prepare(); err != nil || !next.RequireAuth {
		t.Fatal("lost opt-in")
	}
	t.Setenv(authEnv, "false")
	if next, _, _, err := a.prepare(); err != nil || next.RequireAuth {
		t.Fatal("explicit off did not clear opt-in")
	}
}

func TestEmptyRootPasswordPreservesMetadata(t *testing.T) {
	const password = "COMMON_SECURITY_DEFAULTROOTPASSWORD"
	reject := func(t *testing.T, a install) {
		t.Helper()
		t.Setenv(password, "")
		_, _, _, err := a.prepare()
		if p, ok := err.(*problem); !ok || p.Code != "invalid_auth" {
			t.Fatalf("expected invalid_auth, got %v", err)
		}
	}
	t.Run("new", func(t *testing.T) {
		a := fixture(t)
		t.Setenv(authEnv, "true")
		reject(t, a)
		if _, err := os.Stat(filepath.Join(a.data, "instance.json")); !os.IsNotExist(err) {
			t.Fatal("empty password created instance metadata")
		}
	})
	t.Run("existing", func(t *testing.T) {
		a := fixture(t)
		t.Setenv("MILVUS_LOCAL_PORT", "auto")
		t.Setenv(authEnv, "true")
		t.Setenv(password, "temporary-password-only")
		if _, _, _, err := a.prepare(); err != nil {
			t.Fatal(err)
		}
		path := filepath.Join(a.data, "instance.json")
		before, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		t.Setenv(authEnv, "false")
		reject(t, a)
		after, err := os.ReadFile(path)
		if err != nil || !bytes.Equal(before, after) {
			t.Fatal("empty password changed existing instance metadata")
		}
	})
}

func TestAuthenticationProbe(t *testing.T) {
	t.Setenv(authEnv, "false")
	for i, tc := range []struct {
		httpStatus, code        int
		healthy, required, want bool
	}{
		{401, 1800, true, true, true}, {401, 1800, true, false, true}, {401, 1800, false, true, false},
		{403, 1800, true, true, false}, {401, 1100, true, true, false}, {500, 0, true, true, false},
		{200, 1800, true, true, false}, {200, 0, true, true, false}, {200, 0, true, false, true},
	} {
		server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Header.Get("Authorization") != "" {
				t.Error("probe included credentials")
			}
			if r.URL.Path == "/healthz" {
				if tc.healthy {
					fmt.Fprint(w, "OK")
				} else {
					http.Error(w, "pending", 503)
				}
				return
			}
			w.WriteHeader(tc.httpStatus)
			fmt.Fprintf(w, `{"code":%d,"data":[]}`, tc.code)
		}))
		port := server.Listener.Addr().(*net.TCPAddr).Port
		err := (process{Port: port, Metrics: port, RequireAuth: tc.required}).probe(true)
		server.Close()
		if (err == nil) != tc.want {
			t.Errorf("case %d: %v", i, err)
		}
	}
}
