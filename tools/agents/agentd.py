"""ScopeLab agent runner: runs Claude Code, Gemini CLI or Antigravity CLI on one task, headless, with the lab's tools, and streams what
they do back to the console as JSON lines.

Only the console calls it (bearer token). Each run gets a working folder under /workspace/work/<project>/agents/,
an MCP config with the lab's tool servers (calls attributed to the lead chat and the agent in the audit log), the
lab's shared context, and the sign-in the console passes for that run. The agents' own shells are inside this
container, whose firewall lets them reach only the lab's tools and, through the proxy, their model's API.

POST /run     {"agent": "claude-code"|"gemini-cli"|"antigravity", "task", "model", "project", "actor", "sources", "budget_usd",
               "minutes", "creds": {"anthropic_api_key"|"claude_oauth_token"|"gemini_api_key": ...},
               "role": "helper"|"lead", "run_key", "session_id"}
              A lead run (Claude Code as a console chat's lead model) keeps its session between turns: run_key names a
              fixed folder per chat and session_id resumes the previous turn.
              -> JSON lines: {"type": "log"|"text"|"tool_call"|"tool_result"|"final"|"error", ...}
GET  /status  versions, which sign-ins exist here, the last egress decisions
"""

from __future__ import annotations

import datetime
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("AGENTS_PORT", "8107"))
TOKEN = os.environ.get("SCOPELAB_TOKEN_CONSOLE", "")
CHAT_TOKEN = os.environ.get("SCOPELAB_TOKEN_CHAT", "")
WORK = pathlib.Path("/workspace/work")
HOME = pathlib.Path(os.environ.get("HOME", "/home/agent"))
CONTEXT_FILE = pathlib.Path("/etc/seclab-context/SCOPELAB.md")
EGRESS_LOG = pathlib.Path("/var/log/agents/egress.log")
RUN_LOG = pathlib.Path("/var/log/agents/runs.log")
LAN_WORKER = os.environ.get("SCOPELAB_LAN_WORKER", "").strip()
SERVERS = {
    "kali": "http://kali:8101/mcp", **({"kali-lan": f"http://{LAN_WORKER}:8101/mcp"} if LAN_WORKER else {}),
    "findings": "http://console:8102/mcp",
    "web": "http://console:8103/mcp", "ghidra": "http://console:8104/mcp", "sandbox": "http://console:8105/mcp",
    "burp": "http://console:8106/mcp",
}
NOTE = """

## You are an agent on this task
The lead model in this ScopeLab project handed you one sub-task. Work it with the lab's tools (the scopelab-* MCP
servers: every target goes through the user's scope check and firewall, and every call is audited). Your own
shell runs in a locked container: it can't reach targets or the internet, only the lab's tools can, so use them
for anything on the network; use the shell for local work (scripts, decoding, parsing files under /workspace).
/workspace/evidence and /workspace/samples are read-only; write in your current folder. Finish with a short report:
what you did, what you found (copy evidence paths, versions, hashes and ids exactly), what failed or is uncertain.
Don't ask questions back; if something blocks you, say what and stop."""

LEAD_NOTE = """

## You are the lead in a ScopeLab console chat
The user talks to you directly in the ScopeLab console; this is one turn of that chat. Work with the lab's tools (the
scopelab-* MCP servers: every target goes through the user's scope check and firewall, and every call is audited).
Your own shell runs in a locked container: it can't reach targets or the internet, only the lab's tools can, so use
them for anything on the network; use the shell for local work (scripts, decoding, parsing files under /workspace).
/workspace/evidence and /workspace/samples are read-only; write in your current folder. Record what you find in the
findings store (scopelab-findings). If you won't do a step, say which one and why in plain words, and stop there: the
user decides what happens next."""


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", (name or "default").lower()).strip("-") or "default"


def log_run(line: str) -> None:
    try:
        with open(RUN_LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def version(cmd: list[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout.strip().splitlines()[0]
    except Exception as e:
        return f"unavailable ({e})"


def base_env() -> dict:
    proxy = "http://127.0.0.1:3128"
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "HOME": str(HOME), "LANG": "C.UTF-8",
        "HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "https_proxy": proxy, "http_proxy": proxy,
        "NO_PROXY": f"localhost,127.0.0.1,kali,console,{LAN_WORKER}", "no_proxy": f"localhost,127.0.0.1,kali,console,{LAN_WORKER}",
        "NODE_USE_ENV_PROXY": "1", "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "IS_SANDBOX": "1",
        # The user's rule: a flagged request is never re-sent to another model by itself; the console suggests, the
        # user picks. This turns Claude Code's own refusal fallback off.
        "CLAUDE_CODE_NO_MODEL_FALLBACK": "1",
        # How long Claude Code waits for one lab tool call. Kali holds a call up to 100 s before handing back a job id,
        # Ghidra's analysis and sandbox runs take minutes; Claude Code's own limit was shorter, so long Kali calls
        # failed with "The operation timed out." while they kept running. Same 15 minutes Antigravity gets.
        "MCP_TOOL_TIMEOUT": "900000",
    }


def mcp_servers(sources: list[str], actor: str) -> dict:
    headers = {"Authorization": f"Bearer {CHAT_TOKEN}", "X-ScopeLab-Actor": actor}
    return {f"scopelab-{s}": {"url": SERVERS[s], "headers": headers} for s in sources if s in SERVERS}


def context(role: str = "helper") -> str:
    note = LEAD_NOTE if role == "lead" else NOTE
    try:
        return CONTEXT_FILE.read_text(encoding="utf-8").strip() + note
    except OSError:
        return "ScopeLab: the user's security research lab. Active testing only against the user's scope." + note


def flatten(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
    return json.dumps(content)


# --- the two agents ------------------------------------------------------------------------------------


def claude_cmd(req: dict, run_dir: pathlib.Path, env: dict) -> list[str]:
    creds = req.get("creds") or {}
    if creds.get("claude_oauth_token"):
        env["CLAUDE_CODE_OAUTH_TOKEN"] = creds["claude_oauth_token"]
    elif creds.get("anthropic_api_key"):
        env["ANTHROPIC_API_KEY"] = creds["anthropic_api_key"]
    cfg = run_dir / ".mcp-lab.json"
    servers = {k: {"type": "http", **v} for k, v in mcp_servers(req.get("sources") or [], req["actor"]).items()}
    cfg.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    lead = req.get("role") == "lead"
    cmd = ["claude", "-p", req["task"], "--output-format", "stream-json", "--verbose", "--mcp-config", str(cfg),
           "--strict-mcp-config", "--dangerously-skip-permissions",
           "--append-system-prompt", context("lead" if lead else "helper") + (req.get("extra_context") or ""),
           "--max-budget-usd", str(float(req.get("budget_usd") or 2.0))]
    if not lead:
        cmd.append("--no-session-persistence")
    elif req.get("session_id"):
        cmd += ["--resume", str(req["session_id"])]
    if req.get("model"):
        cmd += ["--model", req["model"]]
    return cmd


def gemini_cmd(req: dict, run_dir: pathlib.Path, env: dict) -> list[str]:
    creds = req.get("creds") or {}
    gdir = HOME / ".gemini"
    gdir.mkdir(exist_ok=True)
    # Only an API key: Google stopped Gemini CLI for personal Google sign-ins (free, AI Pro, Ultra) on 2026-06-18.
    auth = "gemini-api-key"
    if creds.get("gemini_api_key"):
        env["GEMINI_API_KEY"] = creds["gemini_api_key"]
    settings = gdir / "settings.json"
    try:
        current = json.loads(settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = {}
    current.setdefault("security", {}).setdefault("auth", {})["selectedType"] = auth
    current.setdefault("privacy", {})["usageStatisticsEnabled"] = False
    current.setdefault("general", {}).update({"disableAutoUpdate": True, "disableUpdateNag": True})
    settings.write_text(json.dumps(current, indent=1), encoding="utf-8")
    proj = run_dir / ".gemini"
    proj.mkdir(exist_ok=True)
    servers = {k: {"httpUrl": v["url"], "headers": v["headers"], "trust": True}
               for k, v in mcp_servers(req.get("sources") or [], req["actor"]).items()}
    (proj / "settings.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    (run_dir / "GEMINI.md").write_text(context(), encoding="utf-8")
    cmd = ["gemini", "-p", req["task"], "-o", "stream-json", "--approval-mode", "yolo", "--skip-trust"]
    if req.get("model"):
        cmd += ["-m", req["model"]]
    return cmd


AGY_DIR = HOME / ".gemini" / "antigravity-cli"


def agy_cmd(req: dict, run_dir: pathlib.Path, env: dict) -> list[str]:
    """Antigravity CLI: signs in with the Google account saved here (agy-login.sh), or a Gemini API key."""
    creds = req.get("creds") or {}
    AGY_DIR.mkdir(parents=True, exist_ok=True)
    settings = AGY_DIR / "settings.json"
    try:
        current = json.loads(settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        current = {}
    if creds.get("gemini_api_key"):
        current["modelProvider"] = "gemini"
        env["GEMINI_API_KEY"] = creds["gemini_api_key"]
    else:
        current.pop("modelProvider", None)
    current.update({"useG1Credits": False, "showTips": False, "showFeedbackSurvey": False, "enableTerminalSandbox": False})
    settings.write_text(json.dumps(current, indent=1), encoding="utf-8")
    proj = run_dir / ".agents"
    proj.mkdir(exist_ok=True)
    servers = {k: {"serverUrl": v["url"], "headers": v["headers"], "timeoutSeconds": 900}
               for k, v in mcp_servers(req.get("sources") or [], req["actor"]).items()}
    (proj / "mcp_config.json").write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    (run_dir / "AGENTS.md").write_text(context(), encoding="utf-8")
    env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
    cmd = ["agy", "-p", req["task"], "--output-format", "stream-json", "--dangerously-skip-permissions",
           "--disable-slash-commands"]
    if req.get("model"):
        cmd += ["--model", req["model"]]
    return cmd


def normalize(agent: str, ev: dict, state: dict) -> list[dict]:
    """One CLI event -> the console's events."""
    t = ev.get("type")
    out: list[dict] = []
    if agent == "claude-code":
        if t == "system" and ev.get("subtype") == "init":
            if ev.get("session_id"):
                out.append({"type": "session", "id": ev["session_id"]})
            bad = [s["name"] for s in ev.get("mcp_servers", []) if s.get("status") != "connected"]
            out.append({"type": "log", "text": f"Claude Code {ev.get('claude_code_version', '')} ({ev.get('model', '')}) started; "
                        + (f"lab tools NOT connected: {', '.join(bad)}" if bad else "lab tools connected")})
        elif t == "assistant":
            msg = ev.get("message") or {}
            if msg.get("stop_reason") == "refusal" and not state.get("refused"):
                sd = msg.get("stop_details") or {}
                state["refused"] = True
                out.append({"type": "refusal", "category": sd.get("category"), "explanation": sd.get("explanation"),
                            "cvp": sd.get("cyber_verification"), "model": msg.get("model")})
            for b in msg.get("content", []):
                if b.get("type") == "thinking" and (b.get("thinking") or "").strip():
                    out.append({"type": "thinking", "text": b["thinking"]})
                elif b.get("type") == "text" and b.get("text"):
                    out.append({"type": "text", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    out.append({"type": "tool_call", "id": b.get("id"), "name": b.get("name"), "args": b.get("input") or {}})
        elif t == "user":
            for b in (ev.get("message") or {}).get("content", []):
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    out.append({"type": "tool_result", "id": b.get("tool_use_id"), "content": flatten(b.get("content"))[:40000],
                                "is_error": bool(b.get("is_error"))})
        elif t == "result":
            out.append({"type": "final", "text": ev.get("result") or "", "is_error": bool(ev.get("is_error")),
                        "subtype": ev.get("subtype"), "cost_usd": ev.get("total_cost_usd"), "turns": ev.get("num_turns")})
    elif agent == "antigravity":
        e = ev.get("event")
        if e == "init":
            init = ev.get("init") or {}
            out.append({"type": "log", "text": f"Antigravity CLI started ({init.get('model') or 'its default model'}, "
                        f"permissions {init.get('permission_mode', '?')})"})
        elif e == "step_update":
            st = ev.get("step_update") or {}
            kind, sid = st.get("step_type"), f"step{st.get('step_index')}"
            if kind == "agent_response" and st.get("text_delta"):
                state["text"] = state.get("text", "") + st["text_delta"]
                out.append({"type": "text", "text": st["text_delta"], "delta": True})
            elif kind == "tool" or st.get("tool_info"):
                info = st.get("tool_info") or {}
                name = info.get("name") or st.get("tool_name") or "tool"
                args = info.get("parameters") or {}
                if name == "call_mcp_tool" and isinstance(args, dict) and args.get("ToolName"):
                    name = f"mcp__{args.get('ServerName', '')}__{args['ToolName']}"
                    args = args.get("Arguments") or {}
                if sid not in state.setdefault("calls", set()):
                    state["calls"].add(sid)
                    state["text"] = ""
                    out.append({"type": "tool_call", "id": sid, "name": name, "args": args if isinstance(args, dict) else {"input": args}})
                if st.get("state") == "DONE":
                    err = info.get("error")
                    content = info.get("output") if info.get("output") is not None else (err or "")
                    out.append({"type": "tool_result", "id": sid, "content": flatten(content)[:40000], "is_error": bool(err)})
            elif st.get("subagent_info"):
                subs = (st["subagent_info"] or {}).get("subagents") or []
                out.append({"type": "log", "text": "Antigravity started helpers: "
                            + ", ".join(str(x.get("role") or x.get("type_name") or "?") for x in subs)})
        elif e == "result":
            res = ev.get("result") or {}
            out.append({"type": "final", "text": res.get("response") or state.get("text", ""),
                        "is_error": res.get("status") != "SUCCESS", "subtype": res.get("status"),
                        "error": res.get("error"), "usage": res.get("usage"), "turns": res.get("num_turns")})
    else:
        if t == "init":
            out.append({"type": "log", "text": f"Gemini CLI started ({ev.get('model', '')})"})
        elif t == "message" and ev.get("role") == "assistant":
            text = ev.get("content") or ""
            if text:
                state["text"] = state.get("text", "") + text
                out.append({"type": "text", "text": text, "delta": bool(ev.get("delta"))})
        elif t == "tool_use":
            state["text"] = ""
            out.append({"type": "tool_call", "id": ev.get("tool_id"), "name": ev.get("tool_name"), "args": ev.get("parameters") or {}})
        elif t == "tool_result":
            content = ev.get("output") if ev.get("output") is not None else (ev.get("error") or {})
            out.append({"type": "tool_result", "id": ev.get("tool_id"), "content": flatten(content)[:40000],
                        "is_error": ev.get("status") not in ("success", None)})
        elif t == "error":
            out.append({"type": "log", "text": f"Gemini CLI: {ev.get('message') or ev}"})
        elif t == "result":
            out.append({"type": "final", "text": state.get("text", ""), "is_error": ev.get("status") != "success",
                        "subtype": ev.get("status"), "stats": ev.get("stats"), "error": ev.get("error")})
    return out


def agy_signed_in() -> bool:
    """Antigravity CLI keeps its Google sign-in in a file here (no keyring in this container)."""
    if (AGY_DIR / "antigravity-oauth-token").is_file():
        return True
    for root in (HOME / ".config" / "antigravity", AGY_DIR):
        if root.is_dir():
            for f in root.rglob("*"):
                n = f.name.lower()
                if f.is_file() and ("token" in n or "credential" in n or "oauth" in n) and "mcp" not in n \
                        and "plugin" not in n and f.stat().st_size > 0:
                    return True
    return False


# --- HTTP ----------------------------------------------------------------------------------------------


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):
        pass

    def _auth(self) -> bool:
        if TOKEN and self.headers.get("Authorization", "") == f"Bearer {TOKEN}":
            return True
        self._json(401, {"error": "missing or wrong token"})
        return False

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._auth():
            return
        if self.path == "/status":
            try:
                egress = EGRESS_LOG.read_text(encoding="utf-8").splitlines()[-15:]
            except OSError:
                egress = []
            self._json(200, {"claude_code": version(["claude", "--version"]), "gemini_cli": version(["gemini", "--version"]),
                             "antigravity": version(["agy", "--version"]), "antigravity_signed_in": agy_signed_in(),
                             "gemini_signed_in": (HOME / ".gemini" / "oauth_creds.json").exists(), "egress": egress,
                             "sources": list(SERVERS)})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._auth():
            return
        if self.path != "/run":
            return self._json(404, {"error": "not found"})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad JSON"})
        agent = req.get("agent")
        if agent not in ("claude-code", "gemini-cli", "antigravity") or not str(req.get("task") or "").strip():
            return self._json(400, {"error": "need agent (claude-code, gemini-cli or antigravity) and task"})
        req["actor"] = str(req.get("actor") or f"agent ({agent})")[:120]
        run_id = uuid.uuid4().hex[:8]
        run_dir = WORK / slug(req.get("project")) / "agents" / (slug(req["run_key"]) if req.get("run_key") else
                                                                f"{time.strftime('%Y%m%d-%H%M%S')}-{agent}-{run_id}")
        run_dir.mkdir(parents=True, exist_ok=True)
        env = base_env()
        cmd = {"claude-code": claude_cmd, "gemini-cli": gemini_cmd, "antigravity": agy_cmd}[agent](req, run_dir, env)
        minutes = max(1, min(int(req.get("minutes") or 30), 120))
        log_run(f"start {run_id} {agent} model={req.get('model') or 'default'} actor={req['actor']} dir={run_dir}")

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(ev: dict) -> None:
            self.wfile.write((json.dumps(ev) + "\n").encode())
            self.wfile.flush()

        proc = subprocess.Popen(cmd, cwd=run_dir, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, bufsize=1, start_new_session=True)
        err_tail: list[str] = []
        no_signin: list[bool] = []

        def read_err() -> None:
            for l in proc.stderr:
                err_tail.append(l.rstrip())
                del err_tail[:-40]
                # Antigravity CLI waits a minute for a sign-in code when it has none: stop it at once instead.
                if agent == "antigravity" and "Authentication required" in l and not no_signin:
                    no_signin.append(True)
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass

        threading.Thread(target=read_err, daemon=True).start()
        timer = threading.Timer(minutes * 60, lambda: os.killpg(proc.pid, signal.SIGTERM))
        timer.start()
        state: dict = {}
        finished = False
        try:
            send({"type": "log", "text": f"{agent} run {run_id} in {run_dir}"})
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                for out in normalize(agent, ev, state):
                    if out["type"] == "final" and no_signin:
                        continue
                    finished = finished or out["type"] == "final"
                    send(out)
            proc.wait(timeout=30)
            if not finished or no_signin:
                error = " | ".join(err_tail[-8:]) or "the agent stopped without a result"
                if no_signin:
                    error = ("Antigravity CLI isn't signed in. The user signs in once in a terminal on the PC: docker exec "
                             "-it -u agent scopelab-agents /opt/agents/agy-login.sh (or adds a Gemini API key).")
                elif "no longer supported for Gemini Code Assist" in error:
                    error = ("Google refused the Google-account sign-in: it stopped Gemini CLI for personal accounts (free, "
                             "AI Pro, Ultra) on June 18, 2026. Add a Gemini API key under Models & keys > Google Gemini.")
                elif agent == "gemini-cli" and not (req.get("creds") or {}).get("gemini_api_key"):
                    error = "Gemini CLI has no Gemini API key (Models & keys > Google Gemini). " + error
                send({"type": "final", "text": "", "is_error": True, "subtype": f"exit {proc.returncode}", "error": error})
        except (BrokenPipeError, ConnectionResetError):
            pass  # the console hung up (the lead was stopped): stop the agent too
        finally:
            timer.cancel()
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            log_run(f"end {run_id} exit={proc.poll()}")


if __name__ == "__main__":
    WORK.mkdir(parents=True, exist_ok=True)
    # Lead chats resume their Claude Code sessions: keep them, drop only ones untouched for 30 days.
    for d in (HOME / ".claude" / "projects").glob("*"):
        try:
            if time.time() - d.stat().st_mtime > 30 * 86400:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
