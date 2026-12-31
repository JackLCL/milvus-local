package lingua

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"net/http"
	"os"
	"strings"
	"sync"
	"time"
)

// Only the compact amd64 3.0.8 layout can opt in. Resource order and hashes
// come from the locked crate archives and the native read-only section.
type asset struct {
	language, sha             string
	files, offset, start, end int
}

const autoSource = "builtin:lingua-3.0.8-amd64"
const maxArchive = 8 << 20

func (a asset) writeTo(dst io.WriterAt, body []byte) error {
	sum := sha256.Sum256(body)
	if hex.EncodeToString(sum[:]) != a.sha {
		return errInvalid
	}
	gz, err := gzip.NewReader(bytes.NewReader(body))
	if err != nil {
		return err
	}
	defer gz.Close()
	ar := tar.NewReader(io.LimitReader(gz, 2*maxArchive))
	prefix := "lingua-" + a.language + "-language-model-1.2.0/models/"
	remaining, skip, pos := a.files, a.offset, a.start
	// No archive paths are extracted. Only the selected byte ranges of the
	// ordered .json.br entries reach the private, unpublished file.
	for remaining != 0 {
		h, err := ar.Next()
		if err != nil {
			return errInvalid
		}
		if h.Typeflag != tar.TypeReg || !strings.HasPrefix(h.Name, prefix) {
			continue
		}
		index := 0
		for remaining&(1<<index) == 0 {
			index++
		}
		if strings.TrimPrefix(h.Name, prefix) != filenames[index] {
			continue
		}
		remaining &^= 1 << index
		if h.Size <= int64(skip) || h.Size > maxArchive || pos >= a.end {
			return errInvalid
		}
		if _, err = io.CopyN(io.Discard, ar, int64(skip)); err != nil {
			return err
		}
		n := min(int(h.Size)-skip, a.end-pos)
		if _, err = io.CopyN(io.NewOffsetWriter(dst, int64(pos)), ar, int64(n)); err != nil {
			return err
		}
		pos += n
		skip = 0
	}
	if pos != a.end {
		return errInvalid
	}
	return nil
}

func (a asset) fetch(ctx context.Context, client *http.Client, dst io.WriterAt) error {
	lib := "lingua-" + a.language + "-language-model"
	target := "https://static.crates.io/crates/" + lib + "/" + lib + "-1.2.0.crate"
	for retry := 0; retry < 2 && ctx.Err() == nil; retry++ {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
		if err != nil {
			return err
		}
		resp, err := client.Do(req)
		if err != nil {
			continue
		}
		if resp.StatusCode != http.StatusOK {
			resp.Body.Close()
			continue
		}
		body, err := io.ReadAll(io.LimitReader(resp.Body, maxArchive+1))
		resp.Body.Close()
		if err != nil {
			continue
		}
		if len(body) > maxArchive {
			return errInvalid
		}
		return a.writeTo(dst, body)
	}
	return errDownload
}

func upstream(dst *os.File) error {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()
	client := &http.Client{Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	jobs := make(chan asset, len(assets))
	for _, a := range assets {
		jobs <- a
	}
	close(jobs)
	var wg sync.WaitGroup
	for i := 0; i < 6; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for a := range jobs {
				if a.fetch(ctx, client, dst) != nil {
					cancel()
					return
				}
			}
		}()
	}
	wg.Wait()
	if ctx.Err() != nil {
		return errDownload
	}
	return nil
}
