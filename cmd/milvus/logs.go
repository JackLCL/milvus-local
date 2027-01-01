package main

import (
	"context"
	"errors"
	"io"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"
)

// Read only the last 64 KiB, as in the original logs command. Keep the
// trailing newline (or partial line) intact when continuing a live stream.
func logTail(f *os.File, size int64) (string, error) {
	start := max(0, size-(64<<10))
	data, err := io.ReadAll(io.NewSectionReader(f, start, size-start))
	if err != nil {
		return "", err
	}
	lines := strings.SplitAfter(string(data), "\n")
	if lines[len(lines)-1] == "" {
		lines = lines[:len(lines)-1]
	}
	return strings.Join(lines[max(0, len(lines)-80):], ""), nil
}

func openLog(path string) (*os.File, os.FileInfo, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, nil, err
	}
	info, err := f.Stat()
	if err == nil && !info.Mode().IsRegular() {
		err = fail("invalid_log", "Expected a regular log file at %s", path)
	}
	if err != nil {
		f.Close()
		return nil, nil, err
	}
	return f, info, nil
}

func (a install) recentLogs() (string, error) {
	f, info, err := openLog(a.log)
	if err != nil {
		return "", err
	}
	defer f.Close()
	tail, err := logTail(f, info.Size())
	return strings.TrimSpace(tail), err
}

type logCursor struct {
	file       *os.File
	offset     int64
	checkpoint [32]byte
}

func (c *logCursor) close() {
	if c.file != nil {
		c.file.Close()
	}
}

// A log can be truncated and grow past the last offset between polls.
// Check the bytes just before the cursor to catch such rewrites.
func (c *logCursor) sample(pos int64) ([32]byte, error) {
	var b [32]byte
	n := min(pos, int64(len(b)))
	_, err := c.file.ReadAt(b[:n], pos-n)
	return b, err
}

// Read a bounded snapshot on each tick so even a busy log can be interrupted.
func (c *logCursor) drain(out io.Writer, size int64) error {
	if c.offset > 0 {
		previous, err := c.sample(c.offset)
		if err != nil && !errors.Is(err, io.EOF) {
			return err
		}
		if err != nil || size < c.offset || previous != c.checkpoint {
			c.offset = 0
		}
	}
	if size == c.offset {
		return nil
	}
	next, err := c.sample(size)
	if errors.Is(err, io.EOF) {
		return nil // The file shrank during this poll. Try again on the next tick.
	}
	if err != nil {
		return err
	}
	c.checkpoint = next
	n, err := io.Copy(out, io.NewSectionReader(c.file, c.offset, size-c.offset))
	c.offset += n
	return err
}

func (c *logCursor) poll(path string, out io.Writer) error {
	if c.file != nil {
		// A restart may rename the log before recreating it. Drain the old
		// descriptor before switching to byte zero of the new file.
		current, pathErr := os.Lstat(path)
		info, err := c.file.Stat()
		if err != nil {
			return err
		}
		if err := c.drain(out, info.Size()); err != nil {
			return err
		}
		if errors.Is(pathErr, os.ErrNotExist) || (pathErr == nil && os.SameFile(info, current)) {
			return nil
		}
		if pathErr != nil {
			return pathErr
		}
	}
	f, info, err := openLog(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	first := c.file == nil
	c.close()
	c.file, c.offset = f, 0
	if !first {
		return c.drain(out, info.Size())
	}
	tail, err := logTail(f, info.Size())
	if err != nil {
		return err
	}
	c.offset = info.Size()
	copy(c.checkpoint[:], tail[max(0, len(tail)-len(c.checkpoint)):])
	_, err = io.WriteString(out, tail)
	return err
}

func (a install) followLogs() error {
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	ticker := time.NewTicker(250 * time.Millisecond)
	defer ticker.Stop()
	var cursor logCursor
	defer cursor.close()
	for {
		if err := cursor.poll(a.log, os.Stdout); err != nil {
			return err
		}
		select {
		case <-ctx.Done():
			return nil
		case <-ticker.C:
		}
	}
}
