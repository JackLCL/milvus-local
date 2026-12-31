"""Generate a go build overlay for the isolated Milvus v3.0.8 snapshot."""

import json
from pathlib import Path

base = Path.cwd()
overlay = base / "overlay"
overlay.mkdir(exist_ok=True)
mapping = {}


def replace(path, edits):
    src = base / "core" / path
    content = src.read_text()
    for old, new, count in edits:
        if content.count(old) != count:
            raise SystemExit(f"Milvus Local overlay no longer applies to {path}")
        content = content.replace(old, new)
    target = overlay / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    mapping[str(src)] = str(target)


# Upstream wildcard listeners remain externally reachable even when a component
# advertises 127.0.0.1. Constrain both advertised addresses and actual binds.
replace(
    "pkg/util/netutil/listener.go",
    [('fmt.Sprintf(":%d", config.', 'fmt.Sprintf("127.0.0.1:%d", config.', 4)],
)
replace(
    "pkg/util/paramtable/grpc_param.go",
    [("funcutil.GetIP(p.IPItem.GetValue())", 'funcutil.GetIP("127.0.0.1")', 1)],
)
replace(
    "internal/http/server.go",
    [('fmt.Sprintf(":%s",', 'fmt.Sprintf("127.0.0.1:%s",', 2)],
)
replace(
    "pkg/eventlog/grpc.go",
    [("grpcListenAddress(localOnly)", "grpcListenAddress(true)", 1)],
)
replace(
    "pkg/util/funcutil/func.go",
    [
        (
            'addr := ":" + strconv.Itoa(port)',
            'addr := "127.0.0.1:" + strconv.Itoa(port)',
            1,
        ),
        ('net.Listen("tcp", ":0")', 'net.Listen("tcp", "127.0.0.1:0")', 1),
    ],
)
# Never share /run/milvus or /tmp/milvus with an unrelated Standalone.
replace(
    "cmd/milvus/util.go",
    [
        (
            'runtimeDir := "/run/milvus"',
            '''if dir := os.Getenv("MILVUS_RUN_DIR"); dir != "" {
		if err := makeRuntimeDir(dir); err != nil {
			fmt.Fprintln(writer, "Cannot create Local runtime directory:", err)
			os.Exit(1)
		}
		return dir
	}
	runtimeDir := "/run/milvus"''',
            1,
        ),
    ],
)
# Role metadata uses a separate upstream path, independent of the PID file.
replace(
    "internal/util/sessionutil/session_util.go",
    [('tmpDir := "/tmp/milvus"', 'tmpDir := os.Getenv("MILVUS_RUN_DIR")', 1)],
)
(base / "overlay.json").write_text(json.dumps({"Replace": mapping}, indent=2))
