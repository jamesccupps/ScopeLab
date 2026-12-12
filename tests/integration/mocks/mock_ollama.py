"""Stand-in Ollama (127.0.0.1:1341) for the Models page: /api/version, /api/tags, /api/pull (streamed progress over
about 3 s, two layers), /api/delete. A model name containing FAILME fails mid-download."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = {"qwen3.5:4b": 3_320_000_000}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if self.path == "/api/version":
            return self._json(200, {"version": "0.40.22-mock"})
        if self.path == "/api/tags":
            return self._json(200, {"models": [{"name": n, "model": n, "size": s, "modified_at": "2026-12-12T00:00:00Z"} for n, s in MODELS.items()]})
        self._json(404, {"error": "not found"})

    def do_DELETE(self):
        b = self._body()
        if b.get("model") in MODELS:
            del MODELS[b["model"]]
            return self._json(200, {})
        self._json(404, {"error": f"model '{b.get('model')}' not found"})

    def do_POST(self):
        if self.path != "/api/pull":
            return self._json(404, {"error": "not found"})
        name = self._body().get("model", "")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(o):
            self.wfile.write((json.dumps(o) + "\n").encode())
            self.wfile.flush()

        send({"status": "pulling manifest"})
        total = [2_000_000_000, 1_000_000_000]
        for step in range(1, 11):
            time.sleep(0.3)
            if "FAILME" in name and step == 5:
                send({"error": "pull model manifest: file does not exist"})
                return
            for i, t in enumerate(total):
                send({"status": f"pulling layer{i}", "digest": f"sha256:{i}", "total": t, "completed": t * step // 10})
        send({"status": "verifying sha256 digest"})
        send({"status": "success"})
        MODELS[name] = sum(total)


ThreadingHTTPServer(("127.0.0.1", 1341), H).serve_forever()
