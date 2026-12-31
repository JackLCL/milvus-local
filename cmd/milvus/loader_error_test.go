package main

import (
	"errors"
	"os"
	"strings"
	"syscall"
	"testing"
)

func TestLoaderFailure(t *testing.T) {
	for _, cause := range []error{syscall.EPERM, syscall.EACCES, syscall.ENOENT, syscall.ENOSYS} {
		for _, err := range []error{cause, &os.PathError{Op: "fork/exec", Path: sealedLoaderPath, Err: cause}} {
			var p *problem
			got := loaderFailure(err)
			if !errors.As(got, &p) || p.Code != "loader_unavailable" || !strings.Contains(p.Message, err.Error()) || !strings.Contains(p.Message, "multi-file") {
				t.Fatalf("missing diagnosis: %v", got)
			}
		}
	}
	for _, cause := range []error{syscall.EMFILE, syscall.ENOMEM, syscall.EAGAIN, syscall.EIO, nil} {
		if loaderFailure(cause) != cause {
			t.Fatalf("misdiagnosed %v", cause)
		}
	}
}
