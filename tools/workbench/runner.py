"""ScopeLab workbench runner.

Listens on a Unix socket (/run/workbench/runner.sock, on a volume shared with the console; only the console's group
999 may open it) and runs one command at a time as the unprivileged user "run" (uid 1500) in
/workspace/work/<project>/. The container has no network at all, so the socket is the only way in.

Protocol: one JSON object per connection, one JSON reply.
  {"op": "ping"}
  {"op": "run", "project": "testing", "command": "python3 x.py", "timeout": 120, "stdin": ""}
  {"op": "write", "project": "testing", "path": "tool/main.c", "content": "..."}
After each command every process left by "run" is killed, so nothing keeps running between calls.

Packages: the only way out is package registries. The runner relays 127.0.0.1:3128 here to the package proxy's
socket (pkgproxy.py, its own container); pip and npm use it as their proxy. Installs go to /opt/pkgs (a volume, kept):
a venv with the system's libraries visible (/opt/pkgs/venv, first on PATH) and npm's global prefix.

Permissions: the work folders are a Windows bind mount where Linux owners and modes are enforced, and the agents'
user (2001) and the console (999) create folders as 0755. The runner (root with DAC_OVERRIDE and FOWNER, no other
powers) does all writes itself and, before each command, makes the project's folders 0777 and files a+rw, so "run"
can write anywhere in its project; code runs with umask 0 so the console and agents can change what it makes.
"""

from __future__ import annotations

import asyncio
import collections
import json
import os
import pathlib
import re
import resource
import signal
import subprocess
import sys
import time

SOCK = pathlib.Path(os.environ.get("WORKBENCH_SOCK", "/run/workbench/runner.sock"))
WORK = pathlib.Path(os.environ.get("WORKBENCH_WORK", "/workspace/work"))
RUN_UID = RUN_GID = 1500
CONSOLE_GID = 999
MAX_TIMEOUT = 1800
HEAD = 1 << 20          # bytes of each stream kept from the start
TAIL = 64 << 10         # and from the end
SHOW_HEAD, SHOW_TAIL = 6000, 4000  # characters returned to the chat when the output is long (local models' context)
SKIP = {".git", "node_modules", "__pycache__", ".venv", "venv", ".workbench", ".cache"}
PROJECT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
PKGS = pathlib.Path(os.environ.get("WORKBENCH_PKGS", "/opt/pkgs"))
PROXY_SOCK = pathlib.Path(os.environ.get("WORKBENCH_PROXY_SOCK", "/run/pkgproxy/proxy.sock"))
PROXY = "http://127.0.0.1:3128"
ENV = {"HOME": "/home/run", "USER": "run", "LOGNAME": "run", "LANG": "C.UTF-8", "MPLBACKEND": "Agg",
       "PYTHONUNBUFFERED": "1", "TERM": "dumb", "PWNLIB_NOTERM": "1",
       "PATH": f"{PKGS}/venv/bin:{PKGS}/node/bin:/usr/local/bin:/usr/bin:/bin", "VIRTUAL_ENV": f"{PKGS}/venv",
       "PIP_NO_CACHE_DIR": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1",
       "NPM_CONFIG_PREFIX": f"{PKGS}/node", "NPM_CONFIG_CACHE": f"{PKGS}/npm-cache", "NODE_PATH": f"{PKGS}/node/lib/node_modules",
       "NPM_CONFIG_UPDATE_NOTIFIER": "false", "NPM_CONFIG_FUND": "false", "NPM_CONFIG_AUDIT": "false",
       "HTTPS_PROXY": PROXY, "https_proxy": PROXY, "HTTP_PROXY": PROXY, "http_proxy": PROXY,
       "NPM_CONFIG_PROXY": PROXY, "NPM_CONFIG_HTTPS_PROXY": PROXY, "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"}
LOCK = asyncio.Lock()


def _limits() -> None:  # in the child, before exec
    os.umask(0)
    resource.setrlimit(resource.RLIMIT_FSIZE, (4 << 30, 4 << 30))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_NOFILE, (4096, 4096))


def open_up(p: pathlib.Path) -> None:
    """Make one folder 0777 / one file a+rw (keeping its execute bits), if it isn't already."""
    try:
        st = p.stat()
        want = 0o777 if p.is_dir() else (st.st_mode & 0o777) | 0o666
        if st.st_mode & 0o777 != want:
            os.chmod(p, want)
    except OSError:
        pass


def snapshot(root: pathlib.Path, cap: int = 20000, fix: bool = False) -> dict[str, tuple[int, int]]:
    """mtime and size of every file under root (skipping SKIP folders); with fix, open up what it walks."""
    out: dict[str, tuple[int, int]] = {}
    stack = [root]
    while stack and len(out) < cap:
        d = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_dir(follow_symlinks=False):
                    if fix and e.stat(follow_symlinks=False).st_mode & 0o777 != 0o777:
                        open_up(pathlib.Path(e.path))
                    if e.name not in SKIP:
                        stack.append(pathlib.Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    if fix and st.st_mode & 0o666 != 0o666:
                        open_up(pathlib.Path(e.path))
                    out[os.path.relpath(e.path, root)] = (st.st_mtime_ns, st.st_size)
            except OSError:
                continue
    return out


def kill_leftovers() -> int:
    """Kill every process owned by "run" (background jobs, daemons): nothing outlives its command."""
    n = 0
    for p in pathlib.Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            status = (p / "status").read_text().splitlines()
            uid = next(int(line.split()[1]) for line in status if line.startswith("Uid:"))
            zombie = any(line.startswith("State:") and "Z" in line.split()[1] for line in status)
            if uid == RUN_UID and not zombie:  # zombies are already dead: tini (init) reaps them
                os.kill(int(p.name), signal.SIGKILL)
                n += 1
        except (OSError, StopIteration, ValueError):
            continue
    return n


class Capture:
    def __init__(self) -> None:
        self.head = bytearray()
        self.tail: collections.deque[bytes] = collections.deque()
        self.tail_len = 0
        self.total = 0

    async def pump(self, stream: asyncio.StreamReader) -> None:
        while chunk := await stream.read(65536):
            self.total += len(chunk)
            room = HEAD - len(self.head)
            if room > 0:
                self.head += chunk[:room]
                chunk = chunk[room:]
            if chunk:
                self.tail.append(chunk)
                self.tail_len += len(chunk)
                while self.tail_len - len(self.tail[0]) > TAIL:
                    self.tail_len -= len(self.tail.popleft())

    def text(self) -> str:
        s = self.head.decode("utf-8", "replace")
        if self.tail:
            t = b"".join(self.tail)[-TAIL:].decode("utf-8", "replace")
            cut = self.total - len(self.head) - min(self.tail_len, TAIL)
            s += (f"\n[... {cut:,} bytes not kept ...]\n" if cut > 0 else "") + t
        return s


def project_dir(project: str) -> pathlib.Path:
    if not PROJECT.match(project):
        raise ValueError(f"bad project name {project!r}")
    cwd = WORK / project
    cwd.mkdir(parents=True, exist_ok=True)
    open_up(cwd)
    return cwd


def make_dirs(base: pathlib.Path, d: pathlib.Path) -> None:
    """mkdir -p under base, every level opened up."""
    todo = []
    while d != base and not d.exists():
        todo.append(d)
        d = d.parent
    for x in reversed(todo):
        x.mkdir(exist_ok=True)
        open_up(x)


def write_in(base: pathlib.Path, rel: str, data: str, append: bool = False) -> pathlib.Path:
    p = (base / rel.strip().lstrip("/")).resolve()
    if p == base or base.resolve() not in p.parents:
        raise ValueError(f"{rel!r} is outside the project's work folder")
    make_dirs(base, p.parent)
    with open(p, "a" if append else "w", encoding="utf-8") as f:
        f.write(data)
    open_up(p)
    return p


def shorten(text: str, log: pathlib.Path, rel: str) -> tuple[str, bool]:
    if len(text) <= SHOW_HEAD + SHOW_TAIL:
        return text, False
    write_in(log.parents[2], rel, text)
    cut = len(text) - SHOW_HEAD - SHOW_TAIL
    return (text[:SHOW_HEAD] + f"\n\n[... {cut:,} characters cut here; the whole output is in {rel} ...]\n\n"
            + text[-SHOW_TAIL:]), True


def write(req: dict) -> dict:
    cwd = project_dir(str(req.get("project") or ""))
    content = str(req.get("content") or "")
    if len(content) > 16 << 20:
        return {"error": "too big (16 MB at most)"}
    p = write_in(cwd, str(req.get("path") or ""), content, bool(req.get("append")))
    return {"ok": True, "path": os.path.relpath(p, cwd), "chars": len(content), "size": p.stat().st_size}


async def run(req: dict) -> dict:
    cwd = project_dir(str(req.get("project") or ""))
    command = str(req.get("command") or "")
    if not command.strip():
        return {"error": "empty command"}
    timeout = max(1, min(int(req.get("timeout") or 120), MAX_TIMEOUT))
    queued = time.monotonic()
    async with LOCK:
        waited = time.monotonic() - queued
        before = await asyncio.to_thread(snapshot, cwd, 20000, True)
        t0 = time.monotonic()
        proc = await asyncio.create_subprocess_exec(
            "/bin/bash", "-c", command, cwd=str(cwd), env=ENV, user=RUN_UID, group=RUN_GID, extra_groups=[],
            start_new_session=True, preexec_fn=_limits,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = Capture(), Capture()
        pumps = asyncio.gather(out.pump(proc.stdout), err.pump(proc.stderr))
        try:
            proc.stdin.write(str(req.get("stdin") or "").encode())
            await proc.stdin.drain()
            proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass
        timed_out = False
        try:
            await asyncio.wait_for(proc.wait(), timeout)
        except asyncio.TimeoutError:
            timed_out = True
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        left = kill_leftovers()
        try:
            await asyncio.wait_for(pumps, 10)
        except asyncio.TimeoutError:
            pass
        await proc.wait()
        secs = time.monotonic() - t0
    after = await asyncio.to_thread(snapshot, cwd)
    changed = sorted((p for p in after if before.get(p) != after[p]), key=lambda p: -after[p][0])
    stamp = time.strftime("%Y%m%d-%H%M%S")
    so, so_cut = shorten(out.text(), cwd / ".workbench" / "logs" / f"{stamp}.out", f".workbench/logs/{stamp}.out")
    se, se_cut = shorten(err.text(), cwd / ".workbench" / "logs" / f"{stamp}.err", f".workbench/logs/{stamp}.err")
    return {"exit": proc.returncode, "timed_out": timed_out, "timeout": timeout, "secs": round(secs, 2),
            "waited": round(waited, 1), "stdout": so, "stderr": se, "cut": so_cut or se_cut, "leftovers_killed": left,
            "files": [[p, after[p][1]] for p in changed[:40]], "files_more": max(0, len(changed) - 40)}


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        line = await reader.readline()
        req = json.loads(line or b"{}")
        op = req.get("op")
        if op == "ping":
            reply = {"ok": True, "python": sys.version.split()[0]}
        elif op == "run":
            reply = await run(req)
        elif op == "write":
            reply = await asyncio.to_thread(write, req)
        else:
            reply = {"error": f"unknown op {op!r}"}
    except Exception as e:  # report, keep serving
        reply = {"error": f"{type(e).__name__}: {e}"}
    try:
        writer.write(json.dumps(reply).encode() + b"\n")
        await writer.drain()
    except (BrokenPipeError, ConnectionResetError):
        pass
    finally:
        writer.close()


async def _pipe(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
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


async def relay(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """127.0.0.1:3128 here -> the package proxy's socket: the workbench's only way out."""
    try:
        up_r, up_w = await asyncio.wait_for(asyncio.open_unix_connection(str(PROXY_SOCK)), 5)
    except (OSError, asyncio.TimeoutError):
        writer.write(b"HTTP/1.1 502 The workbench's package proxy is not running\r\n\r\n")
        writer.close()
        return
    await asyncio.gather(_pipe(reader, up_w), _pipe(up_r, writer))


def prepare_packages() -> None:
    """The kept package area: a venv that also sees the image's libraries, and npm's global folder."""
    PKGS.mkdir(parents=True, exist_ok=True)
    os.chown(PKGS, RUN_UID, RUN_GID)
    if not (PKGS / "venv" / "bin" / "python").exists():
        subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(PKGS / "venv")],
                       user=RUN_UID, group=RUN_GID, extra_groups=[], env=ENV, cwd=str(PKGS), check=False)
    for d in ("node", "npm-cache"):
        (PKGS / d).mkdir(exist_ok=True)
        os.chown(PKGS / d, RUN_UID, RUN_GID)


async def main() -> None:
    prepare_packages()
    pkg_relay = await asyncio.start_server(relay, "127.0.0.1", 3128)
    SOCK.parent.mkdir(parents=True, exist_ok=True)
    os.chown(SOCK.parent, 0, CONSOLE_GID)
    os.chmod(SOCK.parent, 0o750)  # "run" can't even see the socket
    SOCK.unlink(missing_ok=True)
    server = await asyncio.start_unix_server(handle, path=str(SOCK), limit=16 << 20)
    os.chown(SOCK, 0, CONSOLE_GID)
    os.chmod(SOCK, 0o660)
    print(f"workbench runner on {SOCK}; packages through {PROXY} -> {PROXY_SOCK}", flush=True)
    async with server, pkg_relay:
        await asyncio.gather(server.serve_forever(), pkg_relay.serve_forever())


if __name__ == "__main__":
    asyncio.run(main())
