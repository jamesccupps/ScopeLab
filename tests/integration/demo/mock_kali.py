"""A stand-in Kali tool server for the guide's screenshots (127.0.0.1:8199): the same MCP tools by name, returning
canned results for a made-up camera at 192.168.50.20, plus the /api/status and /api/jobs the console's Overview
reads. Nothing is scanned. Runs inside the throwaway console's container (it has the mcp SDK and scope.py)."""
import json
import sys

sys.path.insert(0, "/app")

import uvicorn  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

import scope as scopelib  # noqa: E402

mcp = MCPServer(name="scopelab-kali", version="demo")
EV = "/workspace/evidence/lab-camera"

NMAP = """Starting Nmap 7.95 ( https://nmap.org ) at 2026-12-12 14:02 UTC
Nmap scan report for 192.168.50.20
Host is up (0.0031s latency).
Not shown: 995 closed tcp ports (reset)
PORT     STATE SERVICE  VERSION
22/tcp   open  ssh      Dropbear sshd 2019.78 (protocol 2.0)
80/tcp   open  http     lighttpd 1.4.45
443/tcp  open  ssl/http lighttpd 1.4.45
554/tcp  open  rtsp     Example IPCam rtspd 2.1
8000/tcp open  http-alt
Service Info: Device: webcam

Nmap done: 1 IP address (1 host up) scanned in 14.21 seconds
Full output: """ + EV + "/20261212-140201-nmap_scan-192.168.50.20.txt"

WEB = """http://192.168.50.20 [200 OK] Country[RESERVED][ZZ], HTTPServer[lighttpd/1.4.45], IP[192.168.50.20],
PasswordField[password], Title[IPCam Login], lighttpd[1.4.45]

--- headers
HTTP/1.1 200 OK
Content-Type: text/html
Content-Length: 2214
Server: lighttpd/1.4.45
(no Strict-Transport-Security, Content-Security-Policy or X-Frame-Options)
Full output: """ + EV + "/20261212-140233-web_probe-192.168.50.20.txt"

TLS = """Testing SSL server 192.168.50.20 on port 443 using SNI name 192.168.50.20
  SSL/TLS Protocols:
SSLv2     disabled
SSLv3     disabled
TLSv1.0   enabled
TLSv1.1   enabled
TLSv1.2   enabled
TLSv1.3   disabled
  SSL Certificate:
Signature Algorithm: sha256WithRSAEncryption
RSA Key Strength:    2048
Subject:  IPCam
Issuer:   IPCam (self-signed)
Not valid after:  Mar  1 00:00:00 2024 GMT (expired)
Full output: """ + EV + "/20261212-140301-tls_scan-192.168.50.20.txt"

FFPROBE = """[STREAM]
index=0
codec_name=h264
width=1920
height=1080
r_frame_rate=15/1
[/STREAM]
(no credentials were sent: the stream answered DESCRIBE and SETUP without authentication)
exit code 0"""


@mcp.tool(structured_output=False)
def scope_show() -> str:
    """What's in scope."""
    sc = scopelib.load()
    return "Scope file: scope/scope.yaml (only the user edits it)\n" + "\n".join("  " + e for e in sc.entries)


@mcp.tool(structured_output=False)
async def nmap_scan(targets: list[str], profile: str = "standard", ports: str = "", options: str = "", wait_seconds: int = 60) -> str:
    """Port and service scan with nmap."""
    return NMAP


@mcp.tool(structured_output=False)
async def web_probe(url: str, wait_seconds: int = 60) -> str:
    """Identify a web server."""
    return WEB


@mcp.tool(structured_output=False)
async def tls_scan(host: str, port: int = 443, wait_seconds: int = 60) -> str:
    """TLS versions, ciphers and the certificate."""
    return TLS


@mcp.tool(structured_output=False)
async def run_command(command: str, wait_seconds: int = 60) -> str:
    """A shell command in the Kali container."""
    return FFPROBE if "ffprobe" in command else "exit code 0"


STATUS = {"project": "lab-camera", "running_jobs": 0,
          "firewall": {"applied_at": "2026-12-12T14:00:00+00:00", "errors": [], "warnings": [],
                       "allowed": ["192.168.50.20", "192.168.50.0/24"], "excluded": ["192.168.50.1"],
                       "dns_servers": ["127.0.0.11"]}}


def mcp_app():
    return mcp.streamable_http_app(stateless_http=True, json_response=True)


inner = mcp_app()


async def app(scope, receive, send):
    if scope["type"] == "http" and scope["path"].startswith("/api/"):
        if scope["path"] == "/api/status":
            sc = scopelib.load()
            body = {**STATUS, "scope_entries": sc.entries, "scope_errors": sc.errors, "scope_expired": sc.expired}
        else:
            body = {"jobs": []}
        data = json.dumps(body).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": data})
        return
    await inner(scope, receive, send)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8199, log_level="warning")
