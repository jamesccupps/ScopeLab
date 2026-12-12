"""A stand-in Ollama for the guide's screenshots (127.0.0.1:1341): the Ollama API (version, tags) and an
OpenAI-compatible chat that replays a scripted session: a model looking at a made-up camera at 192.168.50.20 with the
Kali tools (mock_kali.py) and recording what it found with the real findings tools. Nothing real is scanned."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = {"gemma4:12b-it-qat": 7_150_000_000,
          "hf.co/bartowski/xtools-at_Qwensploit-V2-9B-CyberSecurity-Qwen3.5-GGUF:Q4_K_M": 6_900_000_000}
IP = "192.168.50.20"


def svc(port, name, product, version, notes=""):
    return ("findings__record_service", {"address": IP, "port": port, "protocol": "tcp", "state": "open", "name": name,
                                         "product": product, "version": version, "notes": notes})


def finding(title, severity, port, description, evidence, recommendation, status="suspected"):
    return ("findings__record_finding", {"title": title, "severity": severity, "address": IP, "port": port,
                                         "description": description, "evidence": evidence, "status": status,
                                         "recommendation": recommendation, "source": "gemma4:12b-it-qat"})


# One entry per step: (thinking, text, [tool calls]). The last one answers.
SCRIPT = [
    ("A new device. Check what the project knows and what's in scope first.", "", [("findings__project_current", {})]),
    ("Nothing recorded yet. Confirm the camera's address is in scope before touching it.", "", [("kali__scope_show", {})]),
    ("192.168.50.20 is in scope. A standard scan: top 1000 ports with versions.",
     "The camera is in scope. Starting with a port and service scan.", [("kali__nmap_scan", {"targets": [IP], "profile": "standard"})]),
    ("Web on 80 and 443, SSH, RTSP on 554. Look at the web interface first.", "", [("kali__web_probe", {"url": f"http://{IP}"})]),
    ("Login page over plain HTTP, lighttpd 1.4.45, no security headers. Check the TLS side.", "", [("kali__tls_scan", {"host": IP, "port": 443})]),
    ("TLS 1.0/1.1 on, certificate self-signed and expired. RTSP: does the stream need credentials? A read-only probe.", "",
     [("kali__run_command", {"command": f"ffprobe -v error -show_streams rtsp://{IP}:554/stream1"})]),
    ("The stream plays without credentials. Record the device and its services.", "", [
        ("findings__record_asset", {"address": IP, "name": "Lab camera", "kind": "camera", "tags": "demo,iot",
                                    "notes": "Example IPCam, firmware 2.1 (from the RTSP banner)"}),
        svc(22, "ssh", "Dropbear sshd", "2019.78"), svc(80, "http", "lighttpd", "1.4.45", "login page, plain HTTP"),
        svc(443, "https", "lighttpd", "1.4.45", "self-signed certificate, expired"), svc(554, "rtsp", "Example IPCam rtspd", "2.1")]),
    ("Now the findings, each with its evidence.", "", [
        finding("Live video stream needs no password", "high", 554,
                "The RTSP stream at rtsp://192.168.50.20:554/stream1 answered DESCRIBE and SETUP and played without any "
                "credentials: anyone on this network can watch the camera.",
                "ffprobe output in the chat; no credentials were sent.",
                "Turn on RTSP authentication in the camera's settings (or turn RTSP off if unused), and keep the camera "
                "on a separate network from guests.", status="confirmed"),
        finding("Login page served over plain HTTP", "medium", 80,
                "The web interface's login form is served over HTTP on port 80, so the password crosses the network in "
                "clear text.", "web_probe: Title[IPCam Login], PasswordField, HTTP 200 on port 80.",
                "Use https:// only, and turn off the HTTP interface if the camera allows it."),
        finding("Old TLS versions and an expired self-signed certificate", "low", 443,
                "TLS 1.0 and 1.1 are enabled, and the certificate is self-signed and expired in March 2024.",
                "tls_scan: TLSv1.0 enabled, TLSv1.1 enabled, Not valid after Mar 1 2024 (expired).",
                "Update the firmware; if it can't disable TLS 1.0/1.1, keep the camera off networks you don't control."),
        finding("Outdated SSH server", "low", 22,
                "Dropbear 2019.78 is several years old. Whether known issues apply depends on how the vendor built it; "
                "check the vendor's latest firmware first.", "nmap: 22/tcp Dropbear sshd 2019.78.",
                "Update to the vendor's latest firmware; disable SSH if nothing needs it."),
    ]),
    ("Leave a note for the next chat.", "", [("findings__add_note", {
        "text": "Camera 192.168.50.20 surveyed: 4 open services, RTSP stream open without a password (confirmed). Next: "
                "check the vendor's latest firmware version and whether it fixes RTSP auth and TLS; try the web login "
                "for default credentials only with the user's OK (lockout risk).", "address": IP})]),
    ("", """Here's what the camera at **192.168.50.20** exposes:

| Port | Service | Notes |
| --- | --- | --- |
| 22 | SSH (Dropbear 2019.78) | old version |
| 80 | Web interface (lighttpd 1.4.45) | login page over plain HTTP |
| 443 | Web interface over TLS | TLS 1.0/1.1 on, expired self-signed certificate |
| 554 | RTSP video | **plays without a password** |

**Findings** (all in the project, with evidence):
1. **High, confirmed:** the live video stream needs no password: anyone on this network can watch it.
2. **Medium:** the login page is served over plain HTTP.
3. **Low:** old TLS versions and an expired certificate.
4. **Low:** an outdated SSH server (check the vendor's latest firmware).

I didn't change anything on the camera. Next, if you like: look up the vendor's newest firmware and whether it fixes
these, and (with your OK, since it can lock the account) test the web login for default credentials.""", []),
]


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/api/version":
            return self._json({"version": "0.40.22"})
        if self.path == "/api/tags":
            return self._json({"models": [{"name": n, "model": n, "size": s, "modified_at": "2026-12-12T13:00:00Z"} for n, s in MODELS.items()]})
        if self.path == "/api/ps":  # loaded models and their context window, as Ollama reports them
            return self._json({"models": [{"name": n, "model": n, "context_length": 32768} for n in MODELS]})
        if self.path == "/v1/models":
            return self._json({"data": [{"id": n} for n in MODELS]})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if not self.path.endswith("/chat/completions"):
            return self._json({"error": "not found"}, 404)
        msgs = req.get("messages", [])
        last_user = max((i for i, m in enumerate(msgs) if m["role"] == "user"), default=0)
        step = sum(1 for m in msgs[last_user + 1:] if m["role"] == "assistant")
        thinking, text, calls = SCRIPT[min(step, len(SCRIPT) - 1)]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(c):
            self.wfile.write(f"data: {json.dumps(c)}\n\n".encode())
            self.wfile.flush()

        for word in thinking.split(" ") if thinking else []:
            send({"choices": [{"delta": {"reasoning_content": word + " "}}]})
            time.sleep(0.03)
        for i in range(0, len(text), 24):
            send({"choices": [{"delta": {"content": text[i:i + 24]}}]})
            time.sleep(0.02)
        for i, (name, args) in enumerate(calls):
            send({"choices": [{"delta": {"tool_calls": [{"index": i, "id": f"call_{step}_{i}_{time.time_ns()}",
                                                         "function": {"name": name, "arguments": json.dumps(args)}}]}}]})
        send({"choices": [{"delta": {}, "finish_reason": "tool_calls" if calls else "stop"}],
              "usage": {"prompt_tokens": 6100 + 900 * step, "completion_tokens": 180}})
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()


ThreadingHTTPServer(("127.0.0.1", 1341), H).serve_forever()
