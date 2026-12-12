"""ScopeLab console: one process, seven doors.

  :8102  the findings store's MCP tools, for LibreChat and Claude Code (bearer tokens)
  :8103  the web tools (search through the lab's own SearXNG, page reading), same tokens
  :8104  Ghidra's tool server (pyghidra-mcp, in its own container), behind the same tokens
  :8105  the sandbox tools (run a sample in the isolated Hyper-V VM), same tokens
  :8106  Burp Suite's MCP Server (running on the PC), behind the same tokens
  :8108  the workbench tools (write and run code, in the offline workbench container), same tokens
  :3090  the console web app, for you (passphrase sign-in), only published on 127.0.0.1
"""

from __future__ import annotations

import asyncio
import hmac
import os
import re

import uvicorn
from mcp.server.transport_security import TransportSecuritySettings

import findings_mcp
import store
import web
import sandbox_mcp
import web_mcp
import workbench_mcp
import workers
from mcp_proxy import AuthProxy

MCP_PORT = int(os.environ.get("SCOPELAB_PORT", "8102"))
WEB_MCP_PORT = int(os.environ.get("SCOPELAB_WEB_PORT", "8103"))
GHIDRA_PROXY_PORT = int(os.environ.get("SCOPELAB_GHIDRA_PORT", "8104"))
SANDBOX_PORT = int(os.environ.get("SCOPELAB_SANDBOX_PORT", "8105"))
BURP_PROXY_PORT = int(os.environ.get("SCOPELAB_BURP_PORT", "8106"))
WORKBENCH_PORT = int(os.environ.get("SCOPELAB_WORKBENCH_PORT", "8108"))
BURP_URL = os.environ.get("SCOPELAB_BURP_URL", "")
GHIDRA_URL = os.environ.get("SCOPELAB_GHIDRA_URL", "")
TOKENS = {
    name: value
    for name, value in (
        ("librechat", os.environ.get("SCOPELAB_TOKEN_LIBRECHAT", "")),
        ("claude-code", os.environ.get("SCOPELAB_TOKEN_CLAUDE", "")),
        ("console-chat", os.environ.get("SCOPELAB_TOKEN_CHAT", "")),
    )
    if value
}


class BearerAuth:
    def __init__(self, app, path: str = "/mcp"):
        self.app = app
        self.path = path

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path", "").rstrip("/") == self.path:
            auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            client = None
            if auth.startswith("Bearer "):
                given = auth[7:].strip().encode()
                for name, value in TOKENS.items():
                    if hmac.compare_digest(given, value.encode()):
                        client = name
            if client is None:
                await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": b'{"error":"missing or wrong token"}'})
                return
            if client == "console-chat":  # the console's own chat names the chat and model
                actor = dict(scope.get("headers") or []).get(b"x-scopelab-actor", b"").decode("latin-1")
                client = re.sub(r"[^\w .:()/-]", "", actor)[:80] or client
            scope["scopelab_client"] = client
        await self.app(scope, receive, send)


async def run() -> None:
    if not TOKENS:
        raise SystemExit("No SCOPELAB_TOKEN_* set; refusing to start without authentication.")
    with store.db() as con:
        store.write_active_file(store.project(con))
    def mcp_app(server, port: int):
        hosts = [f"{h}:{port}" for h in ("findings", "scopelab-findings", "console", "scopelab-console", "127.0.0.1", "localhost")]
        return BearerAuth(server.streamable_http_app(
            stateless_http=True, json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts, allowed_origins=[]),
        ))

    servers = [
        uvicorn.Server(uvicorn.Config(mcp_app(findings_mcp.mcp, MCP_PORT), host="0.0.0.0", port=MCP_PORT, log_level="warning", proxy_headers=False)),
        uvicorn.Server(uvicorn.Config(mcp_app(web_mcp.mcp, WEB_MCP_PORT), host="0.0.0.0", port=WEB_MCP_PORT, log_level="warning", proxy_headers=False)),
        uvicorn.Server(uvicorn.Config(mcp_app(sandbox_mcp.mcp, SANDBOX_PORT), host="0.0.0.0", port=SANDBOX_PORT, log_level="warning", proxy_headers=False)),
        uvicorn.Server(uvicorn.Config(mcp_app(workbench_mcp.mcp, WORKBENCH_PORT), host="0.0.0.0", port=WORKBENCH_PORT, log_level="warning", proxy_headers=False)),
        uvicorn.Server(uvicorn.Config(web.app, host="0.0.0.0", port=web.PORT, log_level="warning", proxy_headers=False)),
    ]
    if BURP_URL:
        servers.append(uvicorn.Server(uvicorn.Config(AuthProxy(BURP_URL, TOKENS, BURP_PROXY_PORT, host_header="127.0.0.1:9876"),
                                                     host="0.0.0.0", port=BURP_PROXY_PORT, log_level="warning", proxy_headers=False)))
    if GHIDRA_URL:
        servers.append(uvicorn.Server(uvicorn.Config(AuthProxy(GHIDRA_URL, TOKENS, GHIDRA_PROXY_PORT), host="0.0.0.0",
                                                     port=GHIDRA_PROXY_PORT, log_level="warning", proxy_headers=False)))
    await asyncio.gather(*(s.serve() for s in servers), web.scan_loop(), workers.sync_loop())


if __name__ == "__main__":
    asyncio.run(run())
