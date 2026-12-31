"""Test-only deterministic TEI-shaped HTTP service. Never contacts a model provider."""

import json
import signal
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        if self.path != "/embed" or not 0 < length < 65536:
            self.send_error(400)
            return
        inputs = json.loads(self.rfile.read(length))["inputs"]
        b = json.dumps([[1.0, 2.0, 3.0, float(len(s))] for s in inputs]).encode()
        self.send_response(200)
        self.send_header("Content-type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


if __name__ == "__main__":
    # As container PID 1 Python needs an explicit handler to honor Compose stop.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with ThreadingHTTPServer(("127.0.0.1", 8989), Handler) as server:
        server.serve_forever()
