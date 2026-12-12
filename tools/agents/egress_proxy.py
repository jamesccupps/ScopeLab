"""The agents container's only way out to the internet: an HTTPS (CONNECT) proxy that lets through only the model
providers' own API hosts. Runs as the 'egress' user, the only user the firewall lets reach port 443 outside.
Every request is logged (allowed or refused) to /var/log/agents/egress.log."""

from __future__ import annotations

import asyncio
import datetime
import os

ALLOWED = {
    # Claude Code (API key or Claude subscription token)
    "api.anthropic.com", "claude.ai", "console.anthropic.com", "platform.claude.com",
    # Gemini API (Gemini CLI and Antigravity CLI with a key) and Google sign-in (Antigravity CLI). Antigravity's own
    # model hosts are added only after a real run shows them and the user OKs the list. Never telemetry
    # (play.googleapis.com).
    "generativelanguage.googleapis.com", "cloudcode-pa.googleapis.com", "oauth2.googleapis.com",
    "accounts.google.com", "www.googleapis.com",
    # Antigravity CLI's service (plan, quota, model): it can't run without it
    "daily-cloudcode-pa.googleapis.com",
}
LOG = "/var/log/agents/egress.log"
PORT = int(os.environ.get("AGENTS_PROXY_PORT", "3128"))


def log(line: str) -> None:
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


async def pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    try:
        while data := await r.read(65536):
            w.write(data)
            await w.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
    except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        writer.close()
        return
    first = head.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    parts = first.split()
    if len(parts) < 2 or parts[0].upper() != "CONNECT":
        log(f"REFUSED non-CONNECT {first[:120]}")
        writer.write(b"HTTP/1.1 405 Only HTTPS through this proxy\r\n\r\n")
        writer.close()
        return
    host, _, port = parts[1].rpartition(":")
    host = host.strip("[]").lower().rstrip(".")
    if port != "443" or host not in ALLOWED:
        log(f"REFUSED {host}:{port}")
        writer.write(b"HTTP/1.1 403 Not an allowed model API host\r\n\r\n")
        writer.close()
        return
    try:
        up_r, up_w = await asyncio.wait_for(asyncio.open_connection(host, 443), 20)
    except (OSError, asyncio.TimeoutError) as e:
        log(f"FAILED {host}:443 {e}")
        writer.write(b"HTTP/1.1 502 Upstream unreachable\r\n\r\n")
        writer.close()
        return
    log(f"ALLOWED {host}:443")
    writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
    await writer.drain()
    await asyncio.gather(pipe(reader, up_w), pipe(up_r, writer))


async def main() -> None:
    server = await asyncio.start_server(handle, "127.0.0.1", PORT)
    log(f"proxy listening on 127.0.0.1:{PORT}; allowed: {', '.join(sorted(ALLOWED))}")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
