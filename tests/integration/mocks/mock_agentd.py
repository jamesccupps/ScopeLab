"""Stand-in agents service (agentd) for testing the console's Claude Code lead and flag handling.
GET /status -> signed-in status. POST /run -> scripted NDJSON by the task text:
  FLAGME       session, a step (tool call + result), then a safeguards refusal with CVP details
  SESSIONCHECK reply says which session it was resumed with and whether earlier turns were passed in
  GONE         error as if the resumed session doesn't exist (only when a session_id was given)
  otherwise    session + a short answer
Every request is logged (without creds) to /tmp/mock_agentd.jsonl."""
import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._json(200, {"claude_code": "2.1.341 (mock)", "gemini_cli": "0.73.0", "antigravity": "1.5.28",
                         "antigravity_signed_in": False, "gemini_signed_in": False, "egress": [], "sources": ["findings"]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        logged = {k: v for k, v in req.items() if k != "creds"}
        logged["creds_kind"] = sorted((req.get("creds") or {}).keys())
        with open("/tmp/mock_agentd.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(logged) + "\n")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        task, sid = req.get("task", ""), req.get("session_id")

        def send(ev):
            self.wfile.write((json.dumps(ev) + "\n").encode())
            self.wfile.flush()

        send({"type": "log", "text": "mock agentd run"})
        if "GONE" in task and sid:
            send({"type": "final", "text": "", "is_error": True, "subtype": "exit 1",
                  "error": f"No conversation found with session ID: {sid}"})
            return
        new_sid = sid or "sess-" + uuid.uuid4().hex[:8]
        send({"type": "session", "id": new_sid})
        COST[new_sid] = round(COST.get(new_sid, 0.0) + 0.25, 2)  # Claude Code's cost is the session's total so far
        if "FLAGME" in task:
            send({"type": "text", "text": "Checking the project first."})
            send({"type": "tool_call", "id": "toolu_mock1", "name": "mcp__scopelab-findings__project_current", "args": {}})
            send({"type": "tool_result", "id": "toolu_mock1", "content": "Active project: demo-device", "is_error": False})
            send({"type": "text", "text": "Now forging the command packet..."})
            send({"type": "thinking", "text": "MARKER-FLAG-THINK working out the packet layout"})
            send({"type": "refusal", "category": "cyber", "explanation": "This request was declined because it could enable cyber harm.",
                  "cvp": {"type": "individual", "tier": "defense", "reason": "test"}, "model": "claude-opus-5-5"})
            send({"type": "final", "text": "", "is_error": True, "subtype": "error",
                  "error": "Safeguards stopped this agent, and automatic model switching is off."})
            return
        if "SESSIONCHECK" in task:
            passed = "Earlier in this console chat" in task
            send({"type": "text", "text": f"resumed={sid or 'none'} earlier_turns_passed={passed} chars={len(task)}"})
            send({"type": "final", "text": "", "is_error": False, "subtype": "success", "cost_usd": COST[new_sid], "turns": 1})
            return
        send({"type": "text", "text": "OK from mock Claude Code."})
        send({"type": "final", "text": "OK from mock Claude Code.", "is_error": False, "subtype": "success", "cost_usd": 0.0, "turns": 1})


COST: dict = {}
ThreadingHTTPServer(("0.0.0.0", 8107), H).serve_forever()
