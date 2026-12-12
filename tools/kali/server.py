"""ScopeLab Kali tool server: Kali tools for the chat models, over MCP.

Every call is checked against the scope file and written to the audit log before anything runs.
Commands run as the unprivileged user 'runner'; the container's firewall only lets it reach the scope.
Long scans keep running as jobs; their full output goes to /workspace/evidence (workspace/evidence in the ScopeLab folder).
"""

from __future__ import annotations

import asyncio
import contextvars
import datetime
import hashlib
import hmac
import ipaddress
import json
import os
import pathlib
import re
import shlex
import signal
import time
import uuid
from typing import Literal

import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.transport_security import TransportSecuritySettings

import scope as scopelib

PORT = int(os.environ.get("SCOPELAB_PORT", "8101"))
WORKSPACE = pathlib.Path("/workspace")
EVIDENCE = WORKSPACE / "evidence"
AUDIT_FILE = pathlib.Path(os.environ.get("SCOPELAB_AUDIT_FILE", "/var/log/seclab/audit.jsonl"))
FIREWALL_STATUS = pathlib.Path("/run/seclab/firewall.json")
RUN_AS = os.environ.get("SCOPELAB_RUN_AS", "runner")
MAX_RUNTIME = int(os.environ.get("SCOPELAB_MAX_RUNTIME", "7200"))
MAX_WAIT = 100  # seconds a call waits before handing back a job id (clients time out at 120 s)
RETURN_CHARS = 12000

TOKENS = {
    name: value
    for name, value in (
        ("librechat", os.environ.get("SCOPELAB_TOKEN_LIBRECHAT", "")),
        ("claude-code", os.environ.get("SCOPELAB_TOKEN_CLAUDE", "")),
        ("console", os.environ.get("SCOPELAB_TOKEN_CONSOLE", "")),
        ("console-chat", os.environ.get("SCOPELAB_TOKEN_CHAT", "")),
    )
    if value
}

WORDLISTS = {
    "common": "/usr/share/dirb/wordlists/common.txt",
    "big": "/usr/share/dirb/wordlists/big.txt",
}
WORDLIST_DIRS = ("/usr/share/wordlists", "/usr/share/dirb", "/usr/share/seclists", "/workspace")

NMAP_PROFILES = {
    "quick": ["-T4", "-F"],
    "standard": ["-T4", "-sV", "--top-ports", "1000"],
    "full": ["-T4", "-sV", "-p-"],
    "scripts": ["-T4", "-sV", "-sC"],
    "udp": ["-T4", "-sU", "--top-ports", "50"],
    "discovery": ["-sn"],
}
NMAP_BLOCKED = ("-iL", "-iR", "--resume", "-oN", "-oX", "-oG", "-oA", "-oS", "-oM", "--datadir",
                "--servicedb", "--versiondb", "--excludefile", "--stylesheet")


WORKER = os.environ.get("SCOPELAB_WORKER", "")
INSTRUCTIONS = (
    (f"This is the ScopeLab LAN worker '{WORKER}': it sits directly on the user's network (layer 2: ARP discovery, "
     "multicast, UDP broadcasts, devices can connect back to it). Use it for devices on the LAN. " if WORKER else
     "This Kali container runs on the user's PC behind Docker's network translation (TCP works; no layer-2 "
     "discovery, unreliable UDP, nothing can connect back): for devices on the LAN prefer the LAN worker (kali-lan). ") +
    "ScopeLab Kali tools. Call scope_show first: targets must be in the user's scope file; anything else is "
    "refused and the firewall blocks it anyway. Every call is audited. Long scans become jobs: check them "
    "with job_status. Full output is saved under /workspace/evidence (nmap also saves XML there, which the "
    "findings store's import_nmap reads). Record assets, services and findings in the scopelab-findings "
    "tools as you go."
)

mcp = MCPServer(name=f"scopelab-kali-{WORKER}" if WORKER else "scopelab-kali", version="0.1.0", instructions=INSTRUCTIONS)

# --- audit -----------------------------------------------------------------------------------------


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


ACTIVE_PROJECT_FILE = pathlib.Path("/etc/seclab/active_project")
GENESIS = "0" * 64
_last_hash: str | None = None


def active_project() -> str:
    """The project the console says is active (its scope folder is read-only here, so tools can't change it)."""
    try:
        name = ACTIVE_PROJECT_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return "default"
    return name if name and all(c.isalnum() or c in "._-" for c in name) else "default"


def evidence_dir() -> pathlib.Path:
    d = EVIDENCE / active_project()
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o1777)  # the tools (runner) write here too
    return d


def _chain_start() -> str:
    try:
        with AUDIT_FILE.open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))
            lines = [l for l in f.read().splitlines() if l.strip()]
        return hashlib.sha256(lines[-1]).hexdigest() if lines else GENESIS
    except OSError:
        return GENESIS


def audit(event: dict) -> None:
    """Append to the audit log. Each entry carries the SHA-256 of the previous line, so any edit or deletion
    breaks the chain (checked by /api/audit/verify)."""
    global _last_hash
    if _last_hash is None:
        _last_hash = _chain_start()
    AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"ts": _now(), "project": active_project(), **event, "prev": _last_hash}, ensure_ascii=False)
    with AUDIT_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
    _last_hash = hashlib.sha256(line.encode("utf-8")).hexdigest()


# Set by the console API for actions you start from the console.
API_CALLER: contextvars.ContextVar[dict] = contextvars.ContextVar("api_caller", default={"client": "?", "conversation": ""})


def caller(ctx: Context | None) -> dict:
    try:
        req = ctx.request_context.request  # the HTTP request this tool call came in on
        return {"client": req.scope.get("scopelab_client", "?"), "conversation": req.headers.get("x-conversation-id", "")}
    except Exception:
        return dict(API_CALLER.get())


def refuse(ctx: Context | None, tool: str, args: dict, reasons: list[str]) -> str:
    audit({"event": "refused", "tool": tool, "args": args, "reasons": reasons, **caller(ctx)})
    return (
        "REFUSED, nothing was run: " + "; ".join(reasons) + ".\n"
        "Don't try to get around the check. Only the user adds targets. Ask for what you need with "
        "scopelab-findings scope_request, which shows the user an Approve/Deny card and expires by itself:\n"
        "- kind 'target' for a device or host to test for a while (only one the user owns or may test);\n"
        "- kind 'name' for a name or address that only appears as text and is never contacted, like a vendor's "
        "cloud server written back into a device's settings when you clean up, or an NTP or DNS server value;\n"
        "- kind 'relay' (value 'host:port', device '<its IP>') to carry an in-scope device's own connections to its "
        "server through relay_start on the LAN worker, while saving what passes.\n"
        "Never ask for someone else's servers (a vendor's cloud, public services) as a target: they aren't the "
        "user's to authorize."
    )


# --- jobs ------------------------------------------------------------------------------------------


class Job:
    def __init__(self, tool: str, argv: list[str], who: dict):
        self.id = uuid.uuid4().hex[:8]
        self.tool = tool
        self.argv = argv
        self.who = who
        self.started = time.time()
        self.ended: float | None = None
        self.returncode: int | None = None
        self.note = ""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.project = active_project()
        self.out = evidence_dir() / f"{stamp}-{tool}-{self.id}.txt"
        self.extra_files: list[str] = []
        self.proc: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task | None = None
        self.signal_as = RUN_AS  # the user whose processes these are (the relay's belong to 'relay')

    @property
    def running(self) -> bool:
        return self.ended is None

    def elapsed(self) -> int:
        return int((self.ended or time.time()) - self.started)


JOBS: dict[str, Job] = {}


def display_command(argv: list[str], limit: int = 600) -> str:
    """How a job reads in logs and the console: a built-in script shows as its name and arguments."""
    if len(argv) >= 4 and argv[0] == "bash" and argv[1] == "-c":
        shown = shlex.join(argv[3:])  # bash -c SCRIPT NAME ARGS...
    elif len(argv) == 3 and argv[0] == "bash" and argv[1] == "-c":
        shown = argv[2]  # run_command
    else:
        shown = shlex.join(argv)
    return shown if len(shown) <= limit else shown[:limit] + " ..."


async def _signal_group(job: Job, sig: int) -> None:
    """Signal everything the job started. The processes belong to 'runner', so ask as runner."""
    if not job.proc:
        return
    p = await asyncio.create_subprocess_exec(
        "sudo", "-n", "-u", job.signal_as, "--", "/usr/bin/kill", f"-{sig}", "--", f"-{job.proc.pid}",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    await p.wait()


async def stop_job(job: Job, why: str) -> None:
    if not job.running:
        return
    job.note = why
    await _signal_group(job, signal.SIGTERM)
    try:
        await asyncio.wait_for(asyncio.shield(job.task), 10)
    except asyncio.TimeoutError:
        await _signal_group(job, signal.SIGKILL)


async def start_job(tool: str, argv: list[str], who: dict, extra_files: list[str] | None = None,
                    stdin_data: bytes | None = None, launcher: str = "", signal_as: str = "") -> Job:
    """Run argv as the tools' user (runner). A launcher (the relay's) is run through sudo as root instead: it drops
    to its own user at once, and signal_as names that user."""
    job = Job(tool, argv, who)
    job.extra_files = extra_files or []
    if signal_as:
        job.signal_as = signal_as
    fh = open(job.out, "wb")
    shown = display_command(argv)
    fh.write(f"$ {shown}\n# job {job.id}, started {_now()}\n\n".encode())
    fh.flush()
    sudo = ["sudo", "-n", "--", launcher] if launcher else ["sudo", "-n", "-u", RUN_AS, "-H", "--"]
    job.proc = await asyncio.create_subprocess_exec(
        *sudo, *argv,
        stdin=asyncio.subprocess.PIPE if stdin_data is not None else asyncio.subprocess.DEVNULL,
        stdout=fh, stderr=asyncio.subprocess.STDOUT, cwd=str(WORKSPACE), start_new_session=True)
    if stdin_data is not None:
        job.proc.stdin.write(stdin_data)
        await job.proc.stdin.drain()
        job.proc.stdin.close()

    async def watch() -> None:
        try:
            await asyncio.wait_for(job.proc.wait(), MAX_RUNTIME)
        except asyncio.TimeoutError:
            job.note = f"stopped after the {MAX_RUNTIME // 60}-minute limit"
            await _signal_group(job, signal.SIGTERM)
            try:
                await asyncio.wait_for(job.proc.wait(), 10)
            except asyncio.TimeoutError:
                await _signal_group(job, signal.SIGKILL)
                await job.proc.wait()
        job.returncode = job.proc.returncode
        job.ended = time.time()
        fh.write(f"\n# exit {job.returncode}, {job.elapsed()} s{', ' + job.note if job.note else ''}\n".encode())
        fh.close()
        audit({"event": "job_end", "job": job.id, "tool": tool, "exit": job.returncode,
               "seconds": job.elapsed(), "note": job.note, "output": str(job.out)})

    job.task = asyncio.create_task(watch())
    JOBS[job.id] = job
    audit({"event": "job_start", "job": job.id, "tool": tool, "argv": argv, "output": str(job.out), **who})
    return job


def _read_output(job: Job, chars: int, tail_only: bool = False) -> str:
    try:
        data = job.out.read_bytes().decode("utf-8", errors="replace")
    except OSError as e:
        return f"(could not read output: {e})"
    data = data.replace("\r\n", "\n")
    if len(data) <= chars:
        return data
    if tail_only:
        return f"[... {len(data) - chars} earlier characters in the file ...]\n" + data[-chars:]
    head = chars // 3
    return data[:head] + f"\n[... {len(data) - chars} characters cut; full output in {job.out} ...]\n" + data[-(chars - head):]


def report(job: Job, chars: int = RETURN_CHARS) -> str:
    files = ", ".join([str(job.out)] + job.extra_files)
    if job.running:
        return (f"Job {job.id} ({job.tool}) is still running after {job.elapsed()} s. Check it with "
                f"job_status('{job.id}'). Output so far:\n\n" + _read_output(job, min(chars, 4000), tail_only=True))
    state = f"exit {job.returncode}" + (f", {job.note}" if job.note else "")
    return f"Job {job.id} ({job.tool}) finished: {state}, {job.elapsed()} s. Saved: {files}\n\n" + _read_output(job, chars)


async def run_tool(ctx: Context | None, tool: str, argv: list[str], wait_seconds: int,
                   extra_files: list[str] | None = None, stdin_data: bytes | None = None) -> str:
    try:
        job = await start_job(tool, argv, caller(ctx), extra_files, stdin_data)
    except OSError as e:
        audit({"event": "start_failed", "tool": tool, "argv": argv, "error": str(e), **caller(ctx)})
        return f"Could not start {tool}: {e}"
    try:
        await asyncio.wait_for(asyncio.shield(job.task), max(0, min(wait_seconds, MAX_WAIT)))
    except asyncio.TimeoutError:
        pass
    return report(job)


def check_targets(targets: list[str], extra_text: str = "") -> tuple[bool, list[str]]:
    sc = scopelib.load()
    refused = []
    if sc.errors:
        refused += [f"scope file problem: {e}" for e in sc.errors]
    for t in targets:
        ok, reason = scopelib.check(t, sc)
        if scopelib.norm_mac(t):  # tools need an address: say which one, or why not
            refused.append(f"{t} is a MAC address; give the tool its IP address instead ({reason})")
        elif not ok:
            refused.append(reason)
    if extra_text:
        ok, _, bad = scopelib.check_text(extra_text, sc)
        refused += bad
    return not refused, refused


def split_options(options: str) -> list[str]:
    return shlex.split(options) if options.strip() else []


# --- tools -----------------------------------------------------------------------------------------


@mcp.tool(structured_output=False)
def scope_show() -> str:
    """Show the targets the user has put in scope, and what the firewall currently allows."""
    sc = scopelib.load()
    lines = [f"Scope file: {scopelib.SCOPE_FILE_ON_PC} (only the user edits it)"]
    lines.append("In scope:" if sc.entries else "In scope: nothing yet. No target can be touched until the user adds one.")
    lines += [f"  - {e}" for e in sc.entries]
    if sc.temp:
        lines.append("Temporary allowances the user approved (they expire by themselves): " + "; ".join(sc.temp))
    if scopelib.LAYER2 and (v6 := scopelib.scope_v6(sc)):
        by_dev: dict[str, list[str]] = {}
        for ip6, (label, mac) in v6.items():
            by_dev.setdefault(f"{label} ({mac})", []).append(ip6)
        lines.append("IPv6 addresses of in-scope devices, learned from their traffic (in scope too):")
        lines += [f"  - {dev}: {', '.join(sorted(a))}" for dev, a in sorted(by_dev.items())]
    if scopelib.LAYER2:
        own = sorted(a for a in scopelib.own_addresses() if not a.startswith(("127.", "::1", "fe80")))
        if own:
            lines.append("This worker's own addresses (always allowed; they're the lab, not targets): " + ", ".join(own))
    if sc.expired:
        lines.append("Expired (ignored): " + ", ".join(sc.expired))
    if sc.errors:
        lines.append("Problems in the file: " + "; ".join(sc.errors))
    try:
        fw = json.loads(FIREWALL_STATUS.read_text(encoding="utf-8"))
        lines.append(f"Firewall (applied {fw.get('applied_at')}): allows " + (", ".join(fw.get("allowed") or []) or "nothing beyond DNS"))
        if fw.get("excluded"):
            lines.append("Never touched (excluded): " + ", ".join(fw["excluded"]))
        for k in ("warnings", "errors"):
            if fw.get(k):
                lines.append(f"Firewall {k}: " + "; ".join(fw[k]))
    except (OSError, ValueError):
        lines.append("Firewall status not available.")
    return "\n".join(lines)


@mcp.tool(structured_output=False)
async def nmap_scan(
    ctx: Context,
    targets: list[str],
    profile: Literal["quick", "standard", "full", "scripts", "udp", "discovery"] = "standard",
    ports: str = "",
    options: str = "",
    wait_seconds: int = 60,
) -> str:
    """Port and service scan with nmap. Targets: IPs, networks (CIDR) or host names, all in scope.
    profile: quick (top 100 ports), standard (top 1000 + versions), full (all ports + versions),
    scripts (default NSE scripts), udp (top 50 UDP), discovery (which hosts are up).
    ports: e.g. "22,80,443" or "1-1024" (overrides the profile's port choice).
    options: extra nmap flags, e.g. "-Pn" or "--script vuln". Output files are set by the server.
    Saves XML for the findings store's import_nmap."""
    args = {"targets": targets, "profile": profile, "ports": ports, "options": options}
    opts = split_options(options)
    bad = [o for o in opts if any(o == b or o.startswith(b + "=") for b in NMAP_BLOCKED)]
    if bad:
        return refuse(ctx, "nmap_scan", args, [f"option {', '.join(bad)} is not allowed (the server sets inputs and outputs)"])
    ok, refused = check_targets(targets, options)
    if not ok or not targets:
        return refuse(ctx, "nmap_scan", args, refused or ["no target given"])
    argv = ["nmap"]
    if os.environ.get("SCOPELAB_NMAP_PRIVILEGED") == "1":
        argv.append("--privileged")
    prof = list(NMAP_PROFILES[profile])
    if ports:
        prof = [p for p in prof if p not in ("-F", "-p-")]
        if "--top-ports" in prof:
            i = prof.index("--top-ports")
            del prof[i:i + 2]
        prof += ["-p", ports]
    xml = evidence_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}-nmap-{uuid.uuid4().hex[:6]}.xml"
    argv += prof + opts + ["-oX", str(xml), "--"] + targets
    return await run_tool(ctx, "nmap", argv, wait_seconds, [str(xml)])


@mcp.tool(structured_output=False)
async def web_probe(ctx: Context, url: str, wait_seconds: int = 60) -> str:
    """Identify a web server: technologies (whatweb) and response headers. url must be in scope."""
    ok, refused = check_targets([url])
    if not ok:
        return refuse(ctx, "web_probe", {"url": url}, refused)
    script = 'whatweb --color=never -a 1 -- "$1"; echo; echo "--- headers"; curl -sS -k -I --max-time 20 -- "$1"'
    return await run_tool(ctx, "web_probe", ["bash", "-c", script, "web_probe", url], wait_seconds)


@mcp.tool(structured_output=False)
async def web_scan(
    ctx: Context,
    url: str,
    scanner: Literal["nuclei", "nikto"] = "nuclei",
    severity: str = "",
    options: str = "",
    wait_seconds: int = 60,
) -> str:
    """Vulnerability scan of a web app with nuclei (templates) or nikto (server checks). url must be in scope.
    severity (nuclei only): e.g. "medium,high,critical". options: extra flags for the scanner."""
    args = {"url": url, "scanner": scanner, "severity": severity, "options": options}
    ok, refused = check_targets([url], options)
    if not ok:
        return refuse(ctx, "web_scan", args, refused)
    if scanner == "nuclei":
        argv = ["nuclei", "-u", url, "-duc", "-ni", "-nc", "-rl", "50"]
        if severity:
            argv += ["-s", severity]
    else:
        argv = ["nikto", "-h", url, "-ask", "no", "-nointeractive", "-maxtime", "60m"]
    return await run_tool(ctx, scanner, argv + split_options(options), wait_seconds)


@mcp.tool(structured_output=False)
async def content_discovery(
    ctx: Context,
    url: str,
    wordlist: str = "common",
    extensions: str = "",
    options: str = "",
    wait_seconds: int = 60,
) -> str:
    """Find hidden paths and files on a web server with ffuf. url must be in scope; FUZZ marks the spot
    (added at the end if missing). wordlist: "common", "big" or a path under /usr/share/wordlists,
    /usr/share/seclists or /workspace. extensions: e.g. ".php,.bak"."""
    args = {"url": url, "wordlist": wordlist, "extensions": extensions, "options": options}
    ok, refused = check_targets([url], options)
    if not ok:
        return refuse(ctx, "content_discovery", args, refused)
    wl = WORDLISTS.get(wordlist, wordlist)
    real = os.path.realpath(wl)
    if not any(real == d or real.startswith(d + "/") for d in WORDLIST_DIRS) or not os.path.isfile(real):
        return refuse(ctx, "content_discovery", args, [f"wordlist {wordlist!r} not found in the allowed folders"])
    target = url if "FUZZ" in url else url.rstrip("/") + "/FUZZ"
    argv = ["ffuf", "-u", target, "-w", real, "-ac", "-noninteractive", "-json", "-t", "40"]
    if extensions:
        argv += ["-e", extensions]
    return await run_tool(ctx, "ffuf", argv + split_options(options), wait_seconds)


@mcp.tool(structured_output=False)
async def tls_scan(ctx: Context, host: str, port: int = 443, wait_seconds: int = 60) -> str:
    """TLS/SSL check of a service (protocols, ciphers, certificate) with sslscan. host must be in scope."""
    ok, refused = check_targets([host])
    if not ok:
        return refuse(ctx, "tls_scan", {"host": host, "port": port}, refused)
    return await run_tool(ctx, "sslscan", ["sslscan", "--no-colour", f"{scopelib.host_of(host)}:{port}"], wait_seconds)


@mcp.tool(structured_output=False)
async def sql_injection_test(
    ctx: Context,
    url: str,
    data: str = "",
    level: int = 1,
    risk: int = 1,
    options: str = "",
    wait_seconds: int = 60,
) -> str:
    """Test a URL (and optional POST data) for SQL injection with sqlmap, non-interactive.
    level 1-5 and risk 1-3 (higher risk can change data on the target; keep 1 unless the user agreed).
    url must be in scope."""
    args = {"url": url, "data": data, "level": level, "risk": risk, "options": options}
    ok, refused = check_targets([url], options)
    if not ok:
        return refuse(ctx, "sql_injection_test", args, refused)
    outdir = evidence_dir() / "sqlmap"
    argv = ["sqlmap", "-u", url, "--batch", f"--level={max(1, min(level, 5))}", f"--risk={max(1, min(risk, 3))}",
            f"--output-dir={outdir}"]
    if data:
        argv += [f"--data={data}"]
    return await run_tool(ctx, "sqlmap", argv + split_options(options), wait_seconds, [str(outdir)])


@mcp.tool(structured_output=False)
async def exploit_search(ctx: Context, query: str) -> str:
    """Search the local Exploit-DB copy (searchsploit) for public exploits by product, version or CVE.
    Offline; touches no target."""
    terms = split_options(query)
    if not terms:
        return "Give search terms, e.g. 'openssh 9.6' or 'CVE-2024-6387'."
    return await run_tool(ctx, "searchsploit", ["searchsploit", "--disable-colour", "--", *terms], 30)


PCAP_VIEWS = {
    "conversations": ["-q", "-z", "conv,tcp", "-z", "conv,udp"],
    "protocols": ["-q", "-z", "io,phs"],
    "endpoints": ["-q", "-z", "endpoints,ip"],
    "dns": ["-Y", "dns", "-T", "fields", "-E", "header=y", "-e", "frame.time_relative", "-e", "ip.src", "-e", "ip.dst",
            "-e", "dns.flags.response", "-e", "dns.qry.name", "-e", "dns.a", "-e", "dns.aaaa"],
    "http": ["-Y", "http.request", "-T", "fields", "-E", "header=y", "-e", "frame.time_relative", "-e", "ip.src",
             "-e", "ip.dst", "-e", "http.host", "-e", "http.request.method", "-e", "http.request.uri", "-e", "http.user_agent"],
    "tls": ["-Y", "tls.handshake.type == 1", "-T", "fields", "-E", "header=y", "-e", "frame.time_relative", "-e", "ip.src",
            "-e", "ip.dst", "-e", "tcp.dstport", "-e", "tls.handshake.extensions_server_name"],
}


def _workspace_file(path: str) -> str | None:
    p = os.path.realpath(path if os.path.isabs(path) else os.path.join(WORKSPACE, path))
    return p if p.startswith(str(WORKSPACE) + "/") and os.path.isfile(p) else None


@mcp.tool(structured_output=False)
async def pcap_analyze(
    ctx: Context,
    path: str,
    view: Literal["overview", "conversations", "protocols", "endpoints", "dns", "http", "tls", "packets"] = "overview",
    display_filter: str = "",
    max_packets: int = 300,
    wait_seconds: int = 60,
) -> str:
    """Analyze a capture file (pcap/pcapng under /workspace, e.g. a file added on the Files page, under /workspace/samples)
    with tshark. Offline: touches no target. view: overview (file info + protocol mix), conversations,
    protocols, endpoints, dns, http, tls (client hellos and server names), packets (one line each; use
    display_filter, a Wireshark filter like "ip.addr==10.0.0.5 && tcp.port==502")."""
    p = _workspace_file(path)
    if not p:
        return f"{path} is not a file under /workspace."
    if view == "overview":
        argv = ["bash", "-c", 'capinfos -- "$1"; echo; tshark -r "$1" -q -z io,phs', "pcap", p]
    elif view == "packets":
        argv = ["tshark", "-r", p, "-c", str(max(1, min(max_packets, 5000)))]
        if display_filter:
            argv += ["-Y", display_filter]
    else:
        argv = ["tshark", "-r", p] + PCAP_VIEWS[view]
        if display_filter and "-Y" not in PCAP_VIEWS[view]:
            argv += ["-2", "-R", display_filter]
        elif display_filter:
            i = argv.index("-Y")
            argv[i + 1] = f"({argv[i + 1]}) && ({display_filter})"
    return await run_tool(ctx, "tshark", argv, wait_seconds)


@mcp.tool(structured_output=False)
async def file_triage(ctx: Context, path: str, wait_seconds: int = 60) -> str:
    """First look at a binary, firmware image or unknown file under /workspace: type, hashes, size,
    interesting strings, embedded files (binwalk) and, for executables, headers and imports. Offline."""
    p = _workspace_file(path)
    if not p:
        return f"{path} is not a file under /workspace."
    script = r'''
f="$1"
echo "--- file";      file -b -- "$f"
echo "--- size";      stat -c %s -- "$f"
echo "--- hashes";    md5sum -- "$f"; sha256sum -- "$f"
echo "--- embedded (binwalk)"; binwalk "$f" 2>&1 | head -60
if file -b -- "$f" | grep -qiE "ELF|PE32|Mach-O"; then
  echo "--- headers and imports (radare2)"; r2 -q -e scr.color=0 -c "i; ii" "$f" 2>/dev/null | head -120
fi
echo "--- strings (first 150 of length 8+)"; strings -n 8 -- "$f" | head -150
'''
    return await run_tool(ctx, "triage", ["bash", "-c", script, "triage", p], wait_seconds)


@mcp.tool(structured_output=False)
async def firmware_extract(ctx: Context, path: str, wait_seconds: int = 100) -> str:
    """Unpack a firmware image under /workspace (unblob, falling back to binwalk; squashfs, JFFS2, UBI, cramfs,
    cpio, U-Boot images and more) and triage it: system and versions, accounts and password hashes, keys and
    certificates, hard-coded secrets, what starts at boot, network services, the web interface and its CGI
    programs, component versions to check for known issues. Everything is saved under /workspace/evidence.
    Offline: touches no device. Large images take a while: check with job_status."""
    p = _workspace_file(path)
    if not p:
        return f"{path} is not a file under /workspace."
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(p))[:60]
    out = evidence_dir() / f"firmware-{time.strftime('%Y%m%d-%H%M%S')}-{name}"
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o1777)
    return await run_tool(ctx, "firmware", ["/opt/seclab/fw-triage.sh", p, str(out)], wait_seconds, [str(out)])


@mcp.tool(structured_output=False)
async def device_shell(ctx: Context, host: str, commands: list[str], protocol: Literal["telnet", "ssh"] = "telnet",
                       username: str = "", password: str = "", port: int = 0, wait_seconds: int = 90) -> str:
    """Log in to a device in scope over telnet or SSH and run commands (up to 40), e.g. "cat /proc/mtd",
    "uname -a", "ps", "netstat -an", "cat /etc/passwd". The password is passed privately (never logged).
    To copy a flash partition: "cat /dev/mtdblock2 | base64" (or hexdump when there is no base64), then decode
    the saved output with run_command. Old devices often need protocol=telnet."""
    ok, refused = check_targets([host])
    if not ok:
        return refuse(ctx, "device_shell", {"host": host, "protocol": protocol, "commands": commands, "username": username}, refused)
    port = port or (23 if protocol == "telnet" else 22)
    secret = json.dumps({"user": username, "password": password, "commands": commands, "timeout": 20}).encode()
    return await run_tool(ctx, f"{protocol}-shell", ["/opt/seclab/device-shell.py", protocol, scopelib.host_of(host), str(port)],
                          wait_seconds, stdin_data=secret)


@mcp.tool(structured_output=False)
async def passive_discover(ctx: Context, seconds: int = 60, interface: str = "", wait_seconds: int = 100) -> str:
    """Only listen to the network for `seconds` (10-600) and list the devices announcing themselves: ARP, DHCP
    hostnames, mDNS/Bonjour names and services, SSDP/UPnP devices, NetBIOS/LLMNR names, vendors from MAC
    prefixes. Sends nothing, so it needs no scope. Meaningful on the LAN worker (kali-lan), which listens on
    every home network it is on at once (lan0 = the main LAN, iot0 = the IoT network) unless `interface` names
    one; the Kali container on the PC only hears Docker's own network. Captures are saved as evidence."""
    seconds = max(10, min(int(seconds), 600))
    known = [i for i in os.environ.get("SCOPELAB_LAN_IFACE", "").split(",") if i]
    if interface and interface not in known:
        return f"Unknown interface {interface!r}. This machine listens on: {', '.join(known) or 'its default interface'}."
    stamp, uid = time.strftime('%Y%m%d-%H%M%S'), uuid.uuid4().hex[:6]
    pcaps = {i: evidence_dir() / f"{stamp}-passive-{i or 'net'}-{uid}.pcap" for i in ([interface] if interface else known or [""])}
    return await run_tool(ctx, "passive", ["/opt/seclab/passive-discover.py", str(seconds),
                                           *(f"{i}={p}" for i, p in pcaps.items())],
                          max(wait_seconds, seconds + 20), [str(p) for p in pcaps.values()])


@mcp.tool(structured_output=False)
async def discover(ctx: Context, seconds: int = 8, interface: str = "", wait_seconds: int = 120) -> str:
    """Ask the network which devices are there, the way phone apps do: read-only discovery queries to the broadcast
    and multicast discovery addresses (TP-Link Kasa get_sysinfo, UPnP/SSDP, mDNS/Bonjour, WS-Discovery), then
    list who answered with names, models, firmware and services. Every device on that network hears
    the queries (that's how discovery works); nothing else is sent. LAN worker only (kali-lan), on every network it
    is on unless `interface` names one (lan0 = main LAN, iot0 = IoT). To only listen, use passive_discover.
    Results are saved as evidence."""
    if not scopelib.LAYER2:
        return "Discovery queries go out from the LAN worker only: use scopelab-kali-lan's discover."
    seconds = max(3, min(int(seconds), 60))
    known = [i for i in os.environ.get("SCOPELAB_LAN_IFACE", "").split(",") if i]
    if interface and interface not in known:
        return f"Unknown interface {interface!r}. This worker is on: {', '.join(known) or 'its default interface'}."
    ifaces = [interface] if interface else known
    if not ifaces:
        return "No LAN interfaces are configured on this worker (SCOPELAB_LAN_IFACE)."
    return await run_tool(ctx, "discover", ["/opt/seclab/discover.py", str(seconds), *ifaces],
                          max(wait_seconds, (seconds + 30) * len(ifaces)))


@mcp.tool(structured_output=False)
async def run_command(ctx: Context, command: str, wait_seconds: int = 60) -> str:
    """Run a shell command in the Kali container (bash, as an unprivileged user, working folder /workspace).
    For anything the other tools don't cover: dig, smbclient, enum4linux-ng, snmpwalk, hydra, john,
    testssl.sh, gobuster, curl; offline analysis with tshark/tcpdump (captures), binwalk, radare2 (r2),
    yara, strings, objdump, xxd. Every IP, URL or host name in the command must be in scope;
    the firewall blocks anything else. No internet access outside the scope."""
    ok, refused = check_targets([], command)
    if not ok:
        return refuse(ctx, "run_command", {"command": command}, refused)
    return await run_tool(ctx, "command", ["bash", "-c", command], wait_seconds)


def _source_toward(ip: str) -> str:
    """This machine's address on the path to ip (the worker's address on the device's network)."""
    import subprocess
    try:
        out = subprocess.run(["ip", "route", "get", ip], capture_output=True, text=True, timeout=5).stdout.split()
        return out[out.index("src") + 1] if "src" in out else ""
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return ""


@mcp.tool(structured_output=False)
async def relay_start(ctx: Context, device: str, upstream: str, listen_port: int = 0, minutes: int = 30) -> str:
    """Carry one in-scope device's own TCP connections to the server the user approved (its cloud, say) and save
    everything that passes as evidence: both directions of each connection and a log with TLS server names.
    LAN worker only. Needs a relay allowance first: ask the user with scopelab-findings scope_request(kind="relay",
    value="host:port", device="<device IP>", reason=...); they approve it on the console's card. The relay
    listens on this worker's own address on the device's network (port listen_port, default the upstream's port,
    e.g. 443), accepts connections only from that device, and connects to that one upstream (the firewall lets
    only the relay reach it). Point the device at this worker (e.g. set its cloud server to the address this
    returns). Bytes pass unchanged; TLS stays encrypted. It stops when the allowance ends or after `minutes`
    (5-480); stop it sooner with job_cancel."""
    args = {"device": device, "upstream": upstream, "listen_port": listen_port, "minutes": minutes}
    if not scopelib.LAYER2:
        return "The relay runs on the LAN worker only (devices can connect to it there): use scopelab-kali-lan's relay_start."
    hp = scopelib.split_hostport(upstream)
    if not hp:
        return "Give upstream as host:port, e.g. n-devs.tplinkcloud.com:443."
    host, port = hp
    device = device.strip()
    try:
        device = ipaddress.ip_address(device).compressed
    except ValueError:
        return "Give the device as its IP address (scope_show lists the current address of a device in scope by MAC)."
    sc = scopelib.load()
    if not scopelib.device_in_scope(device, sc):
        return refuse(ctx, "relay_start", args, [f"{device} is not an in-scope device"])
    allowance = scopelib.relay_for(device, host, port, sc)
    if not allowance:
        return refuse(ctx, "relay_start", args, [f"no relay allowance in force for {device} -> {host}:{port}"])
    bind = _source_toward(device)
    if not bind:
        return f"Could not tell which of this worker's addresses faces {device}; is it on one of this worker's networks?"
    listen_port = int(listen_port or port)
    if not 0 < listen_port < 65536:
        return "listen_port must be 1-65535."
    seconds = int(max(30, min(max(5, min(int(minutes or 30), 480)) * 60, allowance["until"] - time.time())))
    out = evidence_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}-relay-{uuid.uuid4().hex[:6]}"
    out.mkdir(parents=True, exist_ok=True)
    os.chmod(out, 0o1777)  # the relay user writes here
    argv = ["--device", device, "--upstream", host, "--port", str(port), "--listen", f"{bind}:{listen_port}",
            "--out", str(out), "--seconds", str(seconds)]
    try:
        job = await start_job("relay", argv, caller(ctx), [str(out)], launcher="/opt/seclab/relay-launch", signal_as="relay")
    except OSError as e:
        return f"Could not start the relay: {e}"
    try:
        await asyncio.wait_for(asyncio.shield(job.task), 3)  # a problem at start (port in use, no allowance) shows now
    except asyncio.TimeoutError:
        pass
    head = (f"Relay job {job.id}: point {device} at {bind} port {listen_port}; its connections go on to {host}:{port} and "
            f"are saved in {out}. Watch with job_status('{job.id}'), stop with job_cancel('{job.id}').\n\n")
    return head + report(job)


@mcp.tool(structured_output=False)
async def job_status(job_id: str, chars: int = 8000) -> str:
    """Status and output of a job started by any tool here. Waits up to 20 s if it is about to finish."""
    job = JOBS.get(job_id.strip())
    if not job:
        return f"No job {job_id!r} (jobs are forgotten when the container restarts; outputs stay in /workspace/evidence)."
    if job.running:
        try:
            await asyncio.wait_for(asyncio.shield(job.task), 20)
        except asyncio.TimeoutError:
            pass
    return report(job, max(1000, min(chars, 30000)))


@mcp.tool(structured_output=False)
def job_list() -> str:
    """Jobs since the container started, newest first."""
    if not JOBS:
        return "No jobs yet."
    rows = []
    for job in sorted(JOBS.values(), key=lambda j: j.started, reverse=True)[:30]:
        state = "running" if job.running else f"exit {job.returncode}"
        rows.append(f"{job.id}  {job.tool:<12} {state:<9} {job.elapsed():>6} s  {display_command(job.argv, 120)}")
    return "\n".join(rows)


@mcp.tool(structured_output=False)
async def job_cancel(ctx: Context, job_id: str) -> str:
    """Stop a running job."""
    job = JOBS.get(job_id.strip())
    if not job:
        return f"No job {job_id!r}."
    if not job.running:
        return f"Job {job.id} already finished (exit {job.returncode})."
    await stop_job(job, "cancelled")
    audit({"event": "job_cancel", "job": job.id, **caller(ctx)})
    return f"Job {job.id} stopped."


@mcp.tool(structured_output=False)
def audit_recent(count: int = 20) -> str:
    """The most recent audit log entries (what was run or refused, by which client, when)."""
    try:
        lines = AUDIT_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return "The audit log is empty."
    return "\n".join(lines[-max(1, min(count, 200)):])


# --- HTTP ------------------------------------------------------------------------------------------
#
# /mcp  - the MCP tools, for LibreChat and Claude Code (each with its own token).
# /api  - JSON for the ScopeLab console only (its own token): jobs, audit log, status, and running a tool
#         when you press a button in the console.


def _check_token(scope) -> str | None:
    auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
    if not auth.startswith("Bearer "):
        return None
    given = auth[7:].strip().encode()
    client = None
    for name, value in TOKENS.items():
        if hmac.compare_digest(given, value.encode()):
            client = name
    return client


async def _deny(send, status: int = 401, msg: bytes = b'{"error":"missing or wrong token"}') -> None:
    await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
    await send({"type": "http.response.body", "body": msg})


def _job_dict(job: Job) -> dict:
    return {
        "id": job.id, "tool": job.tool, "command": display_command(job.argv),
        "project": job.project, "client": job.who.get("client"), "conversation": job.who.get("conversation"),
        "started": datetime.datetime.fromtimestamp(job.started, datetime.timezone.utc).isoformat(timespec="seconds"),
        "ended": datetime.datetime.fromtimestamp(job.ended, datetime.timezone.utc).isoformat(timespec="seconds") if job.ended else None,
        "running": job.running, "exit": job.returncode, "seconds": job.elapsed(), "note": job.note,
        "output": str(job.out), "files": job.extra_files,
    }


def _read_audit() -> list[str]:
    try:
        return [l for l in AUDIT_FILE.read_text(encoding="utf-8").splitlines() if l.strip()]
    except OSError:
        return []


def verify_audit() -> dict:
    lines = _read_audit()
    prev_line: str | None = None
    chained = 0
    for i, line in enumerate(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            return {"ok": False, "entries": len(lines), "chained": chained, "broken_at": i + 1, "reason": "not valid JSON"}
        if "prev" in entry:
            want = hashlib.sha256(prev_line.encode("utf-8")).hexdigest() if prev_line is not None else GENESIS
            if entry["prev"] != want:
                return {"ok": False, "entries": len(lines), "chained": chained, "broken_at": i + 1,
                        "reason": "this entry does not follow the one before it (edited, removed or inserted lines)"}
            chained += 1
        prev_line = line
    return {"ok": True, "entries": len(lines), "chained": chained, "unchained_before_chain": len(lines) - chained}


API_TOOLS = {}  # filled below: tools the console's buttons may start


async def api(scope, receive, send) -> None:
    from starlette.requests import Request
    from starlette.responses import JSONResponse

    req = Request(scope, receive)
    path, method = scope["path"], scope["method"]
    token = API_CALLER.set({"client": "console", "conversation": ""})
    try:
        if path == "/api/status" and method == "GET":
            sc = scopelib.load()
            try:
                fw = json.loads(FIREWALL_STATUS.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                fw = None
            resp = {"project": active_project(), "scope_entries": sc.entries, "scope_errors": sc.errors,
                    "scope_expired": sc.expired, "firewall": fw, "running_jobs": sum(j.running for j in JOBS.values())}
        elif path == "/api/jobs" and method == "GET":
            resp = {"jobs": [_job_dict(j) for j in sorted(JOBS.values(), key=lambda j: j.started, reverse=True)]}
        elif path.startswith("/api/jobs/") and method == "GET":
            job = JOBS.get(path.rsplit("/", 1)[-1])
            if not job:
                return await JSONResponse({"error": "no such job (jobs are forgotten when the container restarts)"}, 404)(scope, receive, send)
            chars = max(1000, min(int(req.query_params.get("chars", "60000")), 400000))
            resp = {**_job_dict(job), "text": _read_output(job, chars, tail_only=job.running)}
        elif path.startswith("/api/jobs/") and path.endswith("/cancel") and method == "POST":
            job = JOBS.get(path.split("/")[3])
            if not job:
                return await JSONResponse({"error": "no such job"}, 404)(scope, receive, send)
            await stop_job(job, "cancelled from the console")
            audit({"event": "job_cancel", "job": job.id, "client": "console"})
            resp = _job_dict(job)
        elif path == "/api/audit" and method == "GET":
            lines = _read_audit()
            tail = max(1, min(int(req.query_params.get("tail", "500")), 5000))
            start = max(0, len(lines) - tail)
            resp = {"total": len(lines), "entries": [{"line": start + i + 1, **json.loads(l)} for i, l in enumerate(lines[start:])]}
        elif path == "/api/audit/verify" and method == "GET":
            resp = verify_audit()
        elif path == "/api/run" and method == "POST":
            body = await req.json()
            fn = API_TOOLS.get(body.get("tool", ""))
            if not fn:
                return await JSONResponse({"error": "that tool can't be started from the console"}, 400)(scope, receive, send)
            args = dict(body.get("args") or {})
            args.setdefault("wait_seconds", 5)
            text = await fn(None, **args)
            resp = {"text": text}
        else:
            return await JSONResponse({"error": "not found"}, 404)(scope, receive, send)
        await JSONResponse(resp)(scope, receive, send)
    finally:
        API_CALLER.reset(token)


API_TOOLS.update({
    "firmware_extract": firmware_extract,
    "nmap_scan": nmap_scan, "web_probe": web_probe, "web_scan": web_scan, "content_discovery": content_discovery,
    "tls_scan": tls_scan, "exploit_search": exploit_search, "pcap_analyze": pcap_analyze, "file_triage": file_triage,
    "passive_discover": passive_discover,
})


class Gate:
    """Tokens for everything: /api only for the console, /mcp for LibreChat and Claude Code."""

    def __init__(self, mcp_app):
        self.mcp_app = mcp_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if path.startswith("/api/"):
                if _check_token(scope) != "console":
                    return await _deny(send)
                return await api(scope, receive, send)
            if path.rstrip("/") == "/mcp":
                client = _check_token(scope)
                if client is None:
                    return await _deny(send)
                if client == "console-chat":  # the console's own chat names the chat and model
                    actor = dict(scope.get("headers") or []).get(b"x-scopelab-actor", b"").decode("latin-1")
                    client = "".join(ch for ch in actor if ch.isalnum() or ch in " ._:()/-")[:80] or client
                scope["scopelab_client"] = client
        await self.mcp_app(scope, receive, send)


def main() -> None:
    if not TOKENS:
        raise SystemExit("No SCOPELAB_TOKEN_* set; refusing to start without authentication.")
    hosts = [f"{h}:{PORT}" for h in ("kali", "scopelab-kali", "127.0.0.1", "localhost")]
    hosts += [h for h in os.environ.get("SCOPELAB_EXTRA_HOSTS", "").split(",") if h]
    app = mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=True, allowed_hosts=hosts,
                                                     allowed_origins=[]),
    )
    # A worker on the LAN listens only on its management address (SCOPELAB_BIND), never on the LAN side.
    uvicorn.run(Gate(app), host=os.environ.get("SCOPELAB_BIND", "0.0.0.0"), port=PORT, log_level="warning", proxy_headers=False)


if __name__ == "__main__":
    main()
