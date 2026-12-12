"""Tools for the console's chat: the same MCP servers LibreChat uses, plus workspace file tools.

Tool names are "<server>__<tool>" (kali__nmap_scan, findings__record_finding, exa__web_search_exa, workspace__read).
Calls carry the chat id and model, so the Kali audit log and the findings store say which chat and model did what.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import time

import httpx2 as httpx
import jsonschema

import scope as scopelib

WORKSPACE = pathlib.Path(os.environ.get("SCOPELAB_WORKSPACE", "/workspace"))
CHAT_TOKEN = os.environ.get("SCOPELAB_TOKEN_CHAT", "")

# The LAN worker VM's address (vms/worker); empty when this lab has no worker.
LAN_WORKER = os.environ.get("SCOPELAB_LAN_WORKER", "").strip()

SERVERS = {
    "kali": {"label": "Kali tools", "url": os.environ.get("SCOPELAB_KALI_URL", "http://kali:8101") + "/mcp",
             "token": lambda: CHAT_TOKEN},
    "kali-lan": {"label": "Kali on the LAN (worker)", "url": f"http://{LAN_WORKER}:8101/mcp" if LAN_WORKER else "",
                 "token": lambda: CHAT_TOKEN},
    "findings": {"label": "Findings store", "url": f"http://127.0.0.1:{os.environ.get('SCOPELAB_PORT', '8102')}/mcp",
                 "token": lambda: CHAT_TOKEN},
    "web": {"label": "Web (own search)", "url": f"http://127.0.0.1:{os.environ.get('SCOPELAB_WEB_PORT', '8103')}/mcp",
            "token": lambda: CHAT_TOKEN},
    "sandbox": {"label": "Sandbox VM", "url": f"http://127.0.0.1:{os.environ.get('SCOPELAB_SANDBOX_PORT', '8105')}/mcp",
                "token": lambda: CHAT_TOKEN},
    "workbench": {"label": "Workbench", "url": f"http://127.0.0.1:{os.environ.get('SCOPELAB_WORKBENCH_PORT', '8108')}/mcp",
                  "token": lambda: CHAT_TOKEN},
    "burp": {"label": "Burp Suite", "url": f"http://127.0.0.1:{os.environ.get('SCOPELAB_BURP_PORT', '8106')}/mcp",
             "token": lambda: CHAT_TOKEN},
    "ghidra": {"label": "Ghidra", "url": os.environ.get("SCOPELAB_GHIDRA_URL", "http://ghidra:8000") + "/mcp",
               "token": lambda: ""},
    "exa": {"label": "Web search (Exa)", "url": "https://mcp.exa.ai/mcp", "token": lambda: os.environ.get("EXA_API_KEY", "")},
}
BUILTIN = "workspace"
# "team" is the console's own: local helper models a cloud lead can hand sub-tasks to (team.py).
# "via-helpers" is a switch, not a source: a local lead keeps only the helper tools and helpers (Claude Code, the other
# agents, API models) run the chat's other sources for it, so the local model's small context isn't spent on tools.
VIA_HELPERS = "via-helpers"
ALL_SOURCES = ["kali", "kali-lan", "findings", "web", "ghidra", "sandbox", "workbench", "burp", "exa", BUILTIN, "team", VIA_HELPERS]
DEFAULT_SOURCES = ["kali", "kali-lan", "findings", "web", "ghidra", "sandbox", "workbench", BUILTIN, "team"]  # Exa costs credits: on per chat when wanted
# Optional parts (COMPOSE_PROFILES in .env, passed as SCOPELAB_PROFILES; the VMs by their keys and address).
PROFILES = {p.strip() for p in os.environ.get("SCOPELAB_PROFILES", "").split(",") if p.strip()}
SANDBOX_KEY = pathlib.Path(os.environ.get("SCOPELAB_SANDBOX_KEY", "/run/seclab/keys/sandbox_ed25519"))


def not_set_up(source: str) -> str:
    """Why a tool source isn't part of this lab, or "" when it is (the optional parts the installer can add)."""
    if source == "kali-lan" and not LAN_WORKER:
        return "there is no LAN worker in this lab (docs/lan-worker.md sets one up)"
    if source == "ghidra" and "ghidra" not in PROFILES:
        return "Ghidra isn't installed (run the installer again and tick Ghidra)"
    if source == "sandbox" and not SANDBOX_KEY.exists():
        return "there is no sandbox VM in this lab (docs/sandbox.md sets one up)"
    return ""


def set_up(sources) -> list[str]:
    """The sources that are part of this lab, in order (old chats may list parts that aren't)."""
    return [s for s in sources if not not_set_up(s)]


PROTECTED = ("evidence", "samples")  # tool output and your uploads: read-only for models

_cache: dict[str, tuple[float, list[dict]]] = {}


class ToolError(Exception):
    pass


def _parse_body(text: str) -> dict:
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)
    found = None
    for line in text.splitlines():  # SSE framing (Exa, Ghidra): skip progress notifications, keep the reply
        if line.startswith("data:"):
            data = line[5:].strip()
            if not data:
                continue
            try:
                msg = json.loads(data)
            except ValueError:
                continue
            if "result" in msg or "error" in msg:
                return msg
            found = found or msg
    if found is not None:
        return found
    raise ToolError(f"unexpected reply: {text[:200]}")


async def _rpc(server: str, method: str, params: dict, extra_headers: dict | None = None, timeout: float = 800) -> dict:
    s = SERVERS[server]
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2025-06-18", **(extra_headers or {})}
    token = s["token"]()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10)) as c:
            if method != "initialize":
                init = {"jsonrpc": "2.0", "id": 0, "method": "initialize",
                        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "scopelab-console", "version": "1"}}}
                r0 = await c.post(s["url"], json=init, headers=headers)
                sid = r0.headers.get("mcp-session-id")
                if sid:
                    headers["mcp-session-id"] = sid
                    await c.post(s["url"], json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=headers)
            r = await c.post(s["url"], json=body, headers=headers)
    except httpx.HTTPError as e:
        raise ToolError(f"{s['label']} not reachable: {e}")
    if r.status_code >= 400:
        raise ToolError(f"{s['label']} answered {r.status_code}: {r.text[:200]}")
    data = _parse_body(r.text)
    if "error" in data:
        raise ToolError(f"{s['label']}: {data['error'].get('message', data['error'])}")
    return data.get("result", {})


async def _server_tools(server: str) -> list[dict]:
    cached = _cache.get(server)
    if cached and time.time() - cached[0] < 120:
        return cached[1]
    if server == "exa" and not os.environ.get("EXA_API_KEY"):
        return []
    result = await _rpc(server, "tools/list", {}, timeout=30)
    tools = [{"name": f"{server}__{t['name']}", "raw": t["name"], "server": server,
              "description": f"[{SERVERS[server]['label']}] {t.get('description', '')}".strip(),
              "schema": t.get("inputSchema") or {"type": "object", "properties": {}}}
             for t in result.get("tools", [])]
    _cache[server] = (time.time(), tools)
    return tools


WORKSPACE_TOOLS = [
    {"name": "workspace__list", "raw": "list", "server": BUILTIN,
     "description": "[Workspace] List files and folders under /workspace (on the computer: " + scopelib.host_path("workspace") + "). "
                    "evidence/ holds tool output, samples/ the files the user added, reports/ and handoff/ the store's output.",
     "schema": {"type": "object", "properties": {"path": {"type": "string", "description": "Folder under /workspace; empty for the top."}},
                "required": []}},
    {"name": "workspace__read", "raw": "read", "server": BUILTIN,
     "description": "[Workspace] Read a text file under /workspace. Large files are read in parts (offset/max_chars). "
                    "For binaries use the Kali tools (file_triage, run_command with xxd/strings).",
     "schema": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer", "minimum": 0},
                                                  "max_chars": {"type": "integer", "minimum": 100, "maximum": 100000}},
                "required": ["path"]}},
    {"name": "workspace__write", "raw": "write", "server": BUILTIN,
     "description": "[Workspace] Write a text file under /workspace/work/<project>/ (scripts, notes, decoded data, PoCs). "
                    "evidence/ and samples/ can't be changed, so recorded evidence stays intact.",
     "schema": {"type": "object", "properties": {"path": {"type": "string", "description": "File name or path under work/<project>/"},
                                                  "content": {"type": "string"}},
                "required": ["path", "content"]}},
]


async def gather_tools(sources: list[str]) -> tuple[list[dict], list[str]]:
    """Tools for the chosen sources, and a note per source that couldn't be reached."""
    tools: list[dict] = []
    problems: list[str] = []
    servers = [s for s in set_up(sources) if s in SERVERS]
    results = await asyncio.gather(*(_server_tools(s) for s in servers), return_exceptions=True)
    for s, res in zip(servers, results):
        if isinstance(res, Exception):
            problems.append(f"{SERVERS[s]['label']}: {res}")
        else:
            tools += res
    if BUILTIN in sources:
        tools += WORKSPACE_TOOLS
    return tools, problems


def _resolve(path: str, base: pathlib.Path = WORKSPACE) -> pathlib.Path:
    p = (base / path.lstrip("/").removeprefix("workspace/")).resolve() if not path.startswith(str(WORKSPACE)) else pathlib.Path(path).resolve()
    if p != WORKSPACE.resolve() and WORKSPACE.resolve() not in p.parents:
        raise ToolError("path is outside /workspace")
    return p


def _workspace(raw: str, args: dict, project_slug: str) -> str:
    if raw == "list":
        p = _resolve(args.get("path") or "")
        if not p.is_dir():
            raise ToolError("not a folder")
        out = []
        for c in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:500]:
            out.append(f"{c.name}/" if c.is_dir() else f"{c.name}  ({c.stat().st_size} bytes)")
        return "\n".join(out) or "(empty)"
    if raw == "read":
        p = _resolve(args["path"])
        if not p.is_file():
            raise ToolError("not a file")
        offset, n = int(args.get("offset") or 0), int(args.get("max_chars") or 30000)
        with open(p, "rb") as f:
            f.seek(offset)
            data = f.read(n * 2)
        if b"\0" in data[:4096]:
            raise ToolError("binary file; use the Kali tools (file_triage, xxd, strings)")
        text = data.decode("utf-8", errors="replace")[:n]
        size = p.stat().st_size
        more = f"\n[... {size - offset - len(text.encode())} more bytes; read again with offset]" if offset + len(text.encode()) < size else ""
        return text + more
    if raw == "write":
        base = WORKSPACE / "work" / project_slug
        rel = args["path"].lstrip("/")
        for prefix in ("workspace/", f"work/{project_slug}/"):
            rel = rel.removeprefix(prefix)
        p = _resolve(rel, base)
        if base.resolve() not in p.parents:
            raise ToolError(f"write only under /workspace/work/{project_slug}/")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(args["content"], encoding="utf-8")
        return f"Wrote {len(args['content'])} characters to {p} (on the computer: {scopelib.host_path('workspace', 'work', project_slug, str(p.relative_to(base)))})"
    raise ToolError("unknown workspace tool")


def validate(tool: dict, args) -> str:
    if not isinstance(args, dict):
        return "input was not a JSON object"
    try:
        jsonschema.validate(args, tool["schema"])
    except jsonschema.ValidationError as e:
        return f"input does not match the tool's schema: {e.message}"
    except jsonschema.SchemaError:
        return ""
    return ""


async def call(tool: dict, args: dict, chat_id: str, actor: str, project_slug: str) -> tuple[str, bool]:
    """Run one tool. Returns (text, is_error)."""
    if tool["server"] == BUILTIN:
        try:
            return await asyncio.to_thread(_workspace, tool["raw"], args, project_slug), False
        except (ToolError, OSError, KeyError) as e:
            return f"Error: {e}", True
    headers = {"X-Conversation-Id": chat_id, "X-ScopeLab-Actor": actor[:80]} if tool["server"] != "exa" else {}
    try:
        result = await _rpc(tool["server"], "tools/call", {"name": tool["raw"], "arguments": args}, headers)
    except ToolError as e:
        return f"Error: {e}", True
    parts = []
    for c in result.get("content", []):
        if c.get("type") == "text":
            parts.append(c.get("text", ""))
        else:
            parts.append(f"[{c.get('type')} content]")
    return "\n".join(parts) or "(no output)", bool(result.get("isError"))
