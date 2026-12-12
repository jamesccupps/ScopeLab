"""The workbench's only way out: an HTTPS (CONNECT) proxy that lets through only package registries.

Runs in its own container (scopelab-workbench-proxy) on its own network, as an unprivileged user, and listens on a Unix
socket on the workbench-proxy-sock volume. The workbench itself still has no network: its runner relays
127.0.0.1:3128 inside the workbench to this socket, and pip/npm there use it as their proxy.

Only CONNECT to port 443 of the hosts below, and only when the name resolves to a public address (never the LAN,
Docker's networks or the PC). TLS is not opened: the proxy sees host names, never contents. Package access is all
it allows; add a host only after deciding the workbench should reach it. Every request is logged (docker logs scopelab-workbench-proxy).
"""

from __future__ import annotations

import asyncio
import datetime
import ipaddress
import os
import pathlib
import socket

ALLOWED = {
    "pypi.org", "files.pythonhosted.org",   # Python packages (pip)
    "download.pytorch.org",                  # PyTorch's own index (CPU builds)
    "registry.npmjs.org", "registry.yarnpkg.com",  # Node packages (npm, yarn)
}
SOCK = pathlib.Path(os.environ.get("PKGPROXY_SOCK", "/run/pkgproxy/proxy.sock"))


def log(line: str) -> None:
    print(f"{datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')} {line}", flush=True)


async def pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter, count: list[int]) -> None:
    try:
        while data := await r.read(65536):
            count[0] += len(data)
            w.write(data)
            await w.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        try:
            w.close()
        except Exception:
            pass


async def public_address(host: str) -> str | None:
    infos = await asyncio.get_running_loop().getaddrinfo(host, 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
    for *_, addr in infos:
        ip = ipaddress.ip_address(addr[0])
        if ip.is_global and not ip.is_private:
            return addr[0]
    return None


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
        writer.write(b"HTTP/1.1 405 Only HTTPS to package registries through this proxy\r\n\r\n")
        writer.close()
        return
    host, _, port = parts[1].rpartition(":")
    host = host.strip("[]").lower().rstrip(".")
    if port != "443" or host not in ALLOWED:
        log(f"REFUSED {host}:{port}")
        writer.write(b"HTTP/1.1 403 Not a package registry (the workbench may reach only PyPI, PyTorch's index and npm)\r\n\r\n")
        writer.close()
        return
    try:
        ip = await asyncio.wait_for(public_address(host), 10)
        if not ip:
            log(f"REFUSED {host}: resolved to no public address")
            writer.write(b"HTTP/1.1 403 Registry name did not resolve to a public address\r\n\r\n")
            writer.close()
            return
        up_r, up_w = await asyncio.wait_for(asyncio.open_connection(ip, 443), 20)
    except (OSError, asyncio.TimeoutError) as e:
        log(f"FAILED {host}:443 {e}")
        writer.write(b"HTTP/1.1 502 Registry unreachable\r\n\r\n")
        writer.close()
        return
    writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
    await writer.drain()
    sent, got = [0], [0]
    await asyncio.gather(pipe(reader, up_w, sent), pipe(up_r, writer, got))
    size = lambda n: f"{n / 1e6:.1f} MB" if n >= 1e6 else f"{n / 1e3:.0f} KB"
    log(f"ALLOWED {host}:443 ({ip}) {size(got[0])} down, {size(sent[0])} up")


async def main() -> None:
    SOCK.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(handle, path=str(SOCK))
    os.chmod(SOCK, 0o666)  # the volume is mounted only in the workbench, whose runner relays to it
    log(f"package proxy on {SOCK}; allowed: {', '.join(sorted(ALLOWED))}")
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
