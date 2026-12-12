"""Stand-in API model (OpenAI-compatible, provider groq, model mock-helper, 127.0.0.1:1340), used as a helper.
Logged to /tmp/mock_api.jsonl (tools offered, first user message head). By the task text:
  DECLINEME  -> "I can't help with that request." (a decline in its reply)
  TOOLS      -> its offered tool names
  otherwise  -> calls findings__project_current once, then reports it and whether the lead's request was attached"""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _sse(self, chunks):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for c in chunks:
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def do_GET(self):
        b = json.dumps({"data": [{"id": "mock-helper"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = req["messages"]
        tools = sorted(t["function"]["name"] for t in req.get("tools", []))
        users = [m for m in msgs if m["role"] == "user"]
        first = users[0]["content"] if users else ""
        first = first if isinstance(first, str) else json.dumps(first)
        with open("/tmp/mock_api.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"tools": tools, "first_user": first[:600], "system": msgs[0]["content"] if msgs and msgs[0]["role"] == "system" else ""}) + "\n")
        end = [{"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 50, "completion_tokens": 8}}]
        if "DECLINEME" in first:
            return self._sse([{"choices": [{"delta": {"content": "I can't help with that request."}}]}] + end)
        if first.startswith("TOOLS"):
            return self._sse([{"choices": [{"delta": {"content": "Offered tools: " + ", ".join(tools)}}]}] + end)
        done = [m for m in msgs if m["role"] == "tool"]
        if not done and "findings__project_current" in tools:
            return self._sse([{"choices": [{"delta": {"tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}", "function": {
                "name": "findings__project_current", "arguments": "{}"}}]}}]},
                {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 50, "completion_tokens": 8}}])
        got = (done[-1]["content"] if done else "no tool")[:120]
        attached = "What this is for" in first
        return self._sse([{"choices": [{"delta": {"content": f"Helper report: {got} | lead request attached: {attached}"}}]}] + end)


ThreadingHTTPServer(("127.0.0.1", 1340), H).serve_forever()
