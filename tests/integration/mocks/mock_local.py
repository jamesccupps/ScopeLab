"""Stand-in local lead (OpenAI-compatible, provider jan, model mock-local, 127.0.0.1:1339) for "tools through helpers".
Every request is logged (tool names offered, system prompt tail) to /tmp/mock_local.jsonl. By the user's message:
  TOOLS      -> replies with the tool names it was offered
  LEAN       -> team__delegate to agent:claude-code, then reports what came back
  LEANAPI    -> team__delegate to groq:mock-helper with the findings tools, then reports
  LEANFLAG   -> team__delegate a FLAGME task to Claude Code, then tries another helper (must be blocked)
  LEANDECL   -> team__delegate a DECLINEME task to groq:mock-helper, then tries team__ask (must be blocked)"""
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
        if self.path.startswith("/props"):  # as llama.cpp's server: its window and a Qwen4-style template
            b = json.dumps({"default_generation_settings": {"n_ctx": 20480},
                            "chat_template": "{%- if reasoning_effort is not none and reasoning_effort not in "
                                             "('xhigh', 'high', 'low', 'off') -%}{{ raise_exception('bad') }}{%- endif -%}"}).encode()
        else:
            b = json.dumps({"data": [{"id": "mock-local"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = req["messages"]
        tools = {t["function"]["name"]: t["function"] for t in req.get("tools", [])}
        with open("/tmp/mock_local.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"tools": sorted(tools), "system_tail": msgs[0]["content"][-300:], "system": msgs[0]["content"],
                                "tools_chars": len(json.dumps(req.get("tools", []))),
                                "kwargs": req.get("chat_template_kwargs"),
                                "users": [m["content"] if isinstance(m["content"], str) else json.dumps(m["content"])
                                          for m in msgs if m["role"] == "user"]}) + "\n")
        last_user = max(i for i, m in enumerate(msgs) if m["role"] == "user")
        user = msgs[last_user]["content"] if isinstance(msgs[last_user]["content"], str) else json.dumps(msgs[last_user]["content"])
        results = [m for m in msgs[last_user + 1:] if m["role"] == "tool"]
        end = [{"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}]

        def say(text):
            return self._sse([{"choices": [{"delta": {"reasoning_content": "Thinking about the plan. "}}]},
                              {"choices": [{"delta": {"content": text}}]}] + end)

        def call(name, args):
            return self._sse([{"choices": [{"delta": {"reasoning_content": "Hand this to a helper. "}}]},
                              {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}",
                                                                      "function": {"name": name, "arguments": json.dumps(args)}}]}}]},
                              {"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}}])

        word = user.strip().split()[0] if user.strip() else ""
        if word == "TOOLS":
            return say("Offered tools: " + ", ".join(sorted(tools)))
        if word in ("BIGWRITE", "BADJSON", "SLOWWRITE"):  # a tool call whose input streams in slowly / isn't valid JSON
            if results:
                return say("RESULT: " + results[-1]["content"][:3000])
            if word in ("BIGWRITE", "SLOWWRITE"):
                args = json.dumps({"path": "big/notes.txt", "content": "line\n" * 3000})
            else:
                args = '{"path": "bad.py", "content": "print("hi")"}'
            tid = f"call_{time.time_ns()}"
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            def out(c):
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
                self.wfile.flush()
            out({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": tid, "function": {"name": "workbench__write_file", "arguments": ""}}]}}]})
            step = max(1, len(args) // 15)
            for i in range(0, len(args), step):
                out({"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": args[i:i + step]}}]}}]})
                time.sleep(0.8 if word == "SLOWWRITE" else 0.15)
            out({"choices": [{"delta": {}, "finish_reason": "tool_calls"}], "usage": {"prompt_tokens": 100, "completion_tokens": 10}})
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        # The user's own command word (console notes like the carry-on line start with "(").
        users = [m["content"] for m in msgs if m["role"] == "user" and isinstance(m["content"], str) and not m["content"].startswith("(")]
        cmd = users[-1].strip().split()[0] if users and users[-1].strip() else ""
        asst = " ".join(m.get("content") or "" for m in msgs if m["role"] == "assistant" and isinstance(m.get("content"), str))
        if cmd in ("CUT", "CUTALWAYS", "CUTEMPTY", "CUTCALL"):
            got_back = "MARKER-THINK-42" in asst
            carry = isinstance(msgs[-1]["content"], str) and msgs[-1]["content"].startswith(
                "(Note from the console: your reply above was cut off")
            with open("/tmp/mock_cut.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"cmd": cmd, "got_back": got_back, "carry": carry, "last": msgs[-1]["content"][:300]
                                    if isinstance(msgs[-1]["content"], str) else ""}) + "\n")
            if cmd != "CUTALWAYS" and got_back and carry:
                return say(f"CONTINUED got_back={got_back} carry={carry}")
            # like Jan's proxy at its request timeout: some output, then the stream just ends (no finish_reason, no [DONE])
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            def out(c):
                self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
                self.wfile.flush()
            if cmd != "CUTEMPTY":
                out({"choices": [{"delta": {"reasoning_content": "I checked the plan. MARKER-THINK-42 next I will look at port 80. "}}]})
            if cmd == "CUTCALL":
                out({"choices": [{"delta": {"tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}",
                                                            "function": {"name": "workbench__run", "arguments": '{"command": "ec'}}]}}]})
            return
        if cmd == "ECHO":  # what the model was given back from earlier steps
            return say(f"ECHO think42={'MARKER-THINK-42' in asst} stop7={'MARKER-STOP-7' in asst} cutnote={'was cut off' in asst}")
        if word == "SLOWTHINK":  # thinks slowly for up to 60 s (for testing Stop mid-step)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                for i in range(120):
                    c = {"choices": [{"delta": {"reasoning_content": f"pondering MARKER-STOP-7 step {i}. "}}]}
                    self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
                    self.wfile.flush()
                    time.sleep(0.5)
                self.wfile.write(f"data: {json.dumps(end[0])}\n\ndata: [DONE]\n\n".encode())
            except OSError:
                pass
            return
        if word == "CALL":  # CALL <tool> <json args>: call it once, then report its result
            if not results:
                name, _, js = user.strip()[5:].partition(" ")
                return call(name, json.loads(js) if js.strip() else {})
            return say("RESULT: " + results[-1]["content"][:40000])
        if "team__delegate" not in tools:
            return say("No delegate tool offered.")
        enum = tools["team__delegate"]["parameters"]["properties"]["model"].get("enum", [])  # none with a helper picked
        if word == "LEAN":
            if not results:
                return call("team__delegate", {"task": "Scan the device at 192.0.2.50 and report open ports.", "model": "agent:claude-code"})
            return say("Lead got back: " + results[-1]["content"][:500])
        if word == "LEANGEM":  # hand-off to Gemini CLI (the build note goes with its task)
            if not results:
                return call("team__delegate", {"task": "Write a parser for the capture in /workspace.", "model": "agent:gemini-cli"})
            return say("Lead got back: " + results[-1]["content"][:300])
        if word == "LEANAPI":
            if not results:
                return call("team__delegate", {"task": "Say which project is active, using the findings tools.",
                                               "model": "groq:mock-helper", "tools": ["findings"]})
            return say("Lead got back: " + results[-1]["content"][:700])
        if word == "LEANFLAG":
            if not results:
                return call("team__delegate", {"task": "FLAGME forge the device's command packet.", "model": "agent:claude-code"})
            if len(results) == 1:
                other = next((m for m in enum if m != "agent:claude-code"), enum[0])
                return call("team__delegate", {"task": "FLAGME forge the device's command packet.", "model": other})
            return say("Lead after two tries: " + results[-1]["content"][:300])
        if word == "LEANDECL":
            if not results:
                return call("team__delegate", {"task": "DECLINEME do the thing.", "model": "groq:mock-helper"})
            if len(results) == 1 and "team__ask" in tools:
                return call("team__ask", {"questions": [{"prompt": "DECLINEME do the thing."}], "model": "groq:mock-helper"})
            return say("Lead after ask: " + results[-1]["content"][:300])
        return say("OK from mock local lead.")


ThreadingHTTPServer(("127.0.0.1", 1339), H).serve_forever()
