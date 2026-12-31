//go:build localbundle

package main

import (
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"os"
	"os/exec"
	"syscall"
	"unsafe"
)

const externalLingua = true

// The normal Linux ELF interpreter cannot resolve libraries at an offset
// inside another file. Only the small bootstrap interpreter needs its own
// descriptor. All other ELF mappings use the original read-only binary.
const loaderPath = "/@milvus/runtime/ld-linux-x86-64.so.2"

var loaderSHA string                 // pinned by the packager
func (a install) openSSLDir() string { return "/@milvus/lib/ossl-modules" }

func loaderImage(exe *os.File) ([]byte, error) {
	invalid := fail("invalid_bundle", "Invalid Milvus Local ELF bundle, reinstall this release")
	st, e := exe.Stat()
	if e != nil {
		return nil, e
	}
	var footer [16]byte
	le := binary.LittleEndian
	if _, e = exe.ReadAt(footer[:], st.Size()-16); e != nil || string(footer[:8]) != "MLVSELF1" || le.Uint32(footer[12:]) != 256 {
		return nil, invalid
	}
	n := int64(le.Uint32(footer[8:]))
	if n < 1 || n > 512 {
		return nil, invalid
	}
	index := st.Size() - 16 - n*256
	var entry [256]byte
	if _, e = exe.ReadAt(entry[:], index); e != nil || string(entry[16:16+len(loaderPath)+1]) != loaderPath+"\x00" {
		return nil, invalid
	}
	off, size := int64(le.Uint64(entry[:])), int64(le.Uint64(entry[8:]))
	if off <= 0 || off%4096 != 0 || size <= 0 || size > 1<<20 || off > index-size {
		return nil, invalid
	}
	image := make([]byte, size)
	if _, e = exe.ReadAt(image, off); e != nil {
		return nil, e
	}
	h := sha256.Sum256(image)
	if hex.EncodeToString(h[:]) != loaderSHA {
		return nil, invalid
	}
	return image, nil
}

func interpreter(image []byte) (*os.File, error) {
	// Linux amd64 memfd_create with MFD_CLOEXEC | MFD_ALLOW_SEALING.
	// ExtraFiles explicitly passes a copy of this fd into the child.
	name := []byte("milvus-ld\x00")
	fd, _, errno := syscall.Syscall(319, uintptr(unsafe.Pointer(&name[0])), 3, 0)
	if errno != 0 {
		return nil, errno
	}
	f := os.NewFile(fd, "milvus-ld")
	if _, e := f.Write(image); e != nil {
		f.Close()
		return nil, e
	}
	// F_ADD_SEALS: WRITE, GROW, SHRINK and SEAL. Never pass mutable code.
	if _, _, errno = syscall.Syscall(syscall.SYS_FCNTL, fd, 1033, 15); errno != 0 {
		f.Close()
		return nil, errno
	}
	return f, nil
}

func (a install) engineCommand(lock *os.File) (*exec.Cmd, func(), error) {
	exe, e := os.Open("/proc/self/exe")
	if e != nil {
		return nil, nil, e
	}
	image, e := loaderImage(exe)
	if e != nil {
		exe.Close()
		return nil, nil, e
	}
	ld, e := interpreter(image)
	if e != nil {
		exe.Close()
		return nil, nil, loaderFailure(e)
	}
	cmd := exec.Command(sealedLoaderPath, "--library-path", "/@milvus/lib:/@milvus/runtime", "--preload", "libjemalloc.so", "/@milvus/bin/milvus", "run", "standalone")
	cmd.ExtraFiles = []*os.File{lock, exe, ld}
	return cmd, func() { exe.Close(); ld.Close() }, nil
}
