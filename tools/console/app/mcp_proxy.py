"""A token check in front of a tool server that has none of its own (Ghidra's pyghidra-mcp, Burp's MCP Server).

LibreChat and Claude Code reach Ghidra only through here, with the same per-client tokens as the other ScopeLab
tool servers; the Ghidra container itself publishes no port.
"""

from __future__ import annotations

import hmac

import httpx2 as httpx

HOP = {"host", "authorization", "content-length", "connection", "keep-alive", "transfer-encoding", "upgrade"}


class AuthProxy:
    def __init__(self, upstream: str, tokens: dict[str, str], port: int, host_header: str | None = None):
        self.upstream = upstream.rstrip("/")
        self.host_header = host_header  # for servers that only answer requests addressed to localhost (Burp)
        self.tokens = tokens
        self.hosts = {f"{h}:{port}" for h in ("console", "scopelab-console", "127.0.0.1", "localhost")}

    async def _reply(self, send, status: int, body: bytes) -> None:
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            while True:
                msg = await receive()
                if msg["type"] == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg["type"] == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        if scope["type"] != "http":
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        if headers.get("host") not in self.hosts:
            return await self._reply(send, 421, b'{"error":"wrong host"}')
        if not scope.get("path", "").startswith("/mcp"):
            return await self._reply(send, 404, b'{"error":"not found"}')
        auth = headers.get("authorization", "")
        given = auth[7:].strip().encode() if auth.startswith("Bearer ") else b""
        if not any(hmac.compare_digest(given, v.encode()) for v in self.tokens.values()):
            return await self._reply(send, 401, b'{"error":"missing or wrong token"}')
        body = b""
        while True:
            msg = await receive()
            body += msg.get("body", b"")
            if not msg.get("more_body"):
                break
        url = self.upstream + scope["path"] + (("?" + scope["query_string"].decode()) if scope.get("query_string") else "")
        fwd = {k: v for k, v in headers.items() if k not in HOP and k != "origin"}
        if self.host_header:
            fwd["host"] = self.host_header
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10)) as c:
            try:
                r = await c.send(c.build_request(scope["method"], url, headers=fwd, content=body), stream=True)
            except httpx.HTTPError as e:
                return await self._reply(send, 502, f'{{"error":"tool server not reachable: {type(e).__name__}"}}'.encode())
            try:
                await send({"type": "http.response.start", "status": r.status_code,
                            "headers": [(k.encode("latin-1"), v.encode("latin-1")) for k, v in r.headers.items()
                                        if k.lower() not in HOP]})
                async for chunk in r.aiter_raw():
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            finally:
                await r.aclose()
