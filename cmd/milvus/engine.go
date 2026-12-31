//go:build !localbundle

package main

import (
	"os"
	"os/exec"
	"runtime"
)

const externalLingua = false

func (a install) engineCommand(f *os.File) (*exec.Cmd, func(), error) {
	rt := a.release + "/runtime"
	loader := "ld-linux-x86-64.so.2"
	if runtime.GOARCH == "arm64" {
		loader = "ld-linux-aarch64.so.1"
	}
	cmd := exec.Command(rt+"/"+loader, "--library-path", a.release+"/lib:"+rt,
		"--preload", "libjemalloc.so", a.release+"/bin/milvus", "run", "standalone")

	cmd.ExtraFiles = []*os.File{f}
	return cmd, func() {}, nil
}
func (a install) openSSLDir() string { return a.release + "/lib/ossl-modules" }
