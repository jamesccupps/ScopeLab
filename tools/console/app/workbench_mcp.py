"""ScopeLab workbench tools (scopelab-workbench): write and run code for anything, in the offline workbench container.

The workbench (tools/workbench) has no network at all; its runner listens on a Unix socket on a volume shared with
this container. Commands run as an unprivileged user in /workspace/work/<project>/ (on the PC:
workspace/work/<project> in the ScopeLab folder), the same folder workspace__write writes to, one at a time, with a time limit.
"""

from __future__ import annotations

import asyncio
import json
import os
import time

from mcp.server.mcpserver import Context, MCPServer

import store

SOCK = os.environ.get("SCOPELAB_WORKBENCH_SOCK", "/run/seclab/workbench/runner.sock")

mcp = MCPServer(
    name="scopelab-workbench",
    version="0.1.0",
    instructions=(
        "The workbench is a Linux box (Debian, bash) for writing and running code for anything, security or not: "
        "calculations, scripts, data work, plots, building and testing programs. Python 3.13 with numpy, scipy, pandas, "
        "matplotlib, sympy, networkx, scikit-learn, statsmodels, cryptography, pycryptodome, gmpy2, ecdsa, z3, capstone, "
        "unicorn, pwntools; gcc/g++, make, cmake, gdb, Node.js, git, jq, sqlite3. It works in this project's work folder "
        "(/workspace/work/<project>/). pip install and npm install work (PyPI, PyTorch's index and npm only, through a "
        "proxy; installed packages are kept), but nothing else is online: no web pages, no LAN, and it can't reach "
        "targets (that's the Kali tools' job). Never run malware samples here: that's the sandbox VM."
    ),
)


def who(ctx: Context | None) -> str:
    try:
        return ctx.request_context.request.scope.get("scopelab_client", "?")
    except Exception:
        return "?"


def _project() -> tuple[str, str]:
    with store.db() as con:
        proj = store.project(con)
    return proj, store.slug(proj)


async def _call(req: dict, timeout: float) -> dict:
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_unix_connection(SOCK, limit=32 << 20), 10)
    except (OSError, asyncio.TimeoutError) as e:
        return {"error": f"the workbench isn't reachable ({type(e).__name__}); is the scopelab-workbench container running?"}
    try:
        writer.write(json.dumps(req).encode() + b"\n")
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout)
        return json.loads(line or b'{"error": "the workbench closed the connection"}')
    except asyncio.TimeoutError:
        return {"error": "no answer from the workbench in time"}
    finally:
        writer.close()


def _report(r: dict, what: str) -> str:
    if r.get("error"):
        return f"Workbench error: {r['error']}"
    head = (f"{what}: " + (f"stopped after the {r['timeout']}s time limit" if r.get("timed_out") else f"exit code {r['exit']}")
            + f", {r['secs']}s" + (f" (waited {r['waited']}s for another command to finish)" if r.get("waited", 0) >= 1 else ""))
    parts = [head]
    if r.get("stdout"):
        parts.append("--- stdout ---\n" + r["stdout"].rstrip())
    if r.get("stderr"):
        parts.append("--- stderr ---\n" + r["stderr"].rstrip())
    if not r.get("stdout") and not r.get("stderr"):
        parts.append("(no output)")
    if r.get("files"):
        more = f" (+{r['files_more']} more)" if r.get("files_more") else ""
        parts.append("Files created or changed in the work folder" + more + ":\n"
                     + "\n".join(f"  {p}  ({n:,} bytes)" for p, n in r["files"]))
    if r.get("leftovers_killed"):
        parts.append(f"({r['leftovers_killed']} background process(es) were stopped at the end: nothing keeps running between calls.)")
    return "\n\n".join(parts)


@mcp.tool(structured_output=False)
async def run(ctx: Context, command: str, timeout_seconds: int = 120, stdin: str = "") -> str:
    """Run a shell command (bash) in the workbench, in this project's work folder. Returns exit code, output and the
    files it created or changed. timeout_seconds: 1-1800. Nothing keeps running after the command ends. Online: only
    pip install / npm install (kept between runs)."""
    proj, slug = _project()
    t = max(1, min(int(timeout_seconds or 120), 1800))
    r = await _call({"op": "run", "project": slug, "command": command, "timeout": t, "stdin": stdin}, t + 120)
    try:
        with store.db() as con:
            store.event(con, who(ctx), "workbench", f"Ran in the workbench: {command[:160]}",
                        {"command": command[:4000], "exit": r.get("exit"), "secs": r.get("secs"), "files": r.get("files")}, proj=proj)
    except Exception:
        pass
    return _report(r, "Ran")


@mcp.tool(structured_output=False)
async def python(ctx: Context, code: str, timeout_seconds: int = 120) -> str:
    """Run Python 3 code in the workbench (saved as a script in the work folder's .workbench/snippets/, then run there).
    Print what you want to see; save plots and data as files. timeout_seconds: 1-1800. Missing a library? Use run
    with "pip install <name>" first."""
    proj, slug = _project()
    name = time.strftime("%Y%m%d-%H%M%S") + f"-{time.time_ns() % 1000000:06d}.py"
    w = await _call({"op": "write", "project": slug, "path": f".workbench/snippets/{name}", "content": code}, 60)
    if w.get("error"):
        return f"Workbench error: {w['error']}"
    t = max(1, min(int(timeout_seconds or 120), 1800))
    r = await _call({"op": "run", "project": slug, "command": f"python3 .workbench/snippets/{name}", "timeout": t}, t + 120)
    try:
        with store.db() as con:
            store.event(con, who(ctx), "workbench", f"Ran Python in the workbench ({len(code.splitlines())} lines)",
                        {"script": f"work/{slug}/.workbench/snippets/{name}", "exit": r.get("exit"), "secs": r.get("secs"),
                         "files": r.get("files")}, proj=proj)
    except Exception:
        pass
    return _report(r, f"Ran .workbench/snippets/{name}")


@mcp.tool(structured_output=False)
async def write_file(ctx: Context, path: str, content: str, append: bool = False) -> str:
    """Write a text file in this project's work folder (path relative to it, e.g. "tool/main.c"); folders are made
    as needed. append=true adds to the end instead (write a long file in parts). Then build or run it with run."""
    proj, slug = _project()
    rel = path.strip().lstrip("/").removeprefix("workspace/").removeprefix(f"work/{slug}/")
    w = await _call({"op": "write", "project": slug, "path": rel, "content": content, "append": bool(append)}, 60)
    if w.get("error"):
        return f"Not written: {w['error']}"
    try:
        with store.db() as con:
            store.event(con, who(ctx), "workbench", f"{'Added to' if append else 'Wrote'} {w['path']} ({len(content):,} characters)",
                        {"path": f"work/{slug}/{w['path']}"}, proj=proj)
    except Exception:
        pass
    return (f"{'Added' if append else 'Wrote'} {len(content):,} characters to {w['path']} (in /workspace/work/{slug}/)"
            + (f"; it now has {w['size']:,} bytes." if append and w.get("size") is not None else "."))
