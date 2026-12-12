"""ScopeLab workers: Kali tool servers on other machines (first: the LAN worker VM on this PC).

The console keeps each worker in step and brings its results home:
- pushes scope.yaml and the active project to the worker whenever they change (its firewall re-reads them);
- pulls new evidence and samples from the worker into /workspace, under evidence/<project>/worker-<name>/,
  where the workspace scan hashes and lists them like any other tool output.
Workers are reached over SSH on a management link only.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import pathlib
import shutil
import tarfile
import time

import store

# SCOPELAB_WORKERS: "name=host" pairs, comma separated, e.g. "lan=10.251.0.10" (the address vms/worker gives it)
WORKERS = dict(p.split("=", 1) for p in os.environ.get("SCOPELAB_WORKERS", "").split(",") if "=" in p)
KEY_SRC = pathlib.Path(os.environ.get("SCOPELAB_WORKER_KEY", "/run/seclab/keys/worker_ed25519"))
KNOWN_SRC = pathlib.Path(os.environ.get("SCOPELAB_WORKER_KNOWN_HOSTS", "/run/seclab/keys/worker_known_hosts"))
REMOTE = "/srv/seclab"
_pushed: dict[str, str] = {}
status: dict[str, dict] = {}


def _opts() -> list[str]:
    d = pathlib.Path("/tmp/scopelab-worker-ssh")
    d.mkdir(mode=0o700, exist_ok=True)
    key, known = d / "key", d / "known_hosts"
    if not key.exists():
        shutil.copyfile(KEY_SRC, key)
        os.chmod(key, 0o600)
    if KNOWN_SRC.exists():
        shutil.copyfile(KNOWN_SRC, known)
    return ["-i", str(key), "-o", f"UserKnownHostsFile={known}", "-o", "StrictHostKeyChecking=yes",
            "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR"]


async def _ssh(host: str, cmd: str, stdin: bytes | None = None, timeout: float = 120) -> tuple[int, bytes]:
    p = await asyncio.create_subprocess_exec("ssh", *_opts(), f"analyst@{host}", cmd,
                                             stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(p.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        p.kill()
        return 124, b"timed out"
    return p.returncode or 0, out if p.returncode == 0 else (err or out)


async def push_scope(name: str, host: str) -> None:
    scope = (store.SCOPE_DIR / "scope.yaml").read_bytes() if (store.SCOPE_DIR / "scope.yaml").exists() else b"targets: []\n"
    active = (store.SCOPE_DIR / "active_project").read_bytes() if (store.SCOPE_DIR / "active_project").exists() else b"default\n"
    temp = (store.SCOPE_DIR / "temp_allow.json").read_bytes() if (store.SCOPE_DIR / "temp_allow.json").exists() else b'{"entries": []}'
    digest = hashlib.sha256(scope + b"\0" + active + b"\0" + temp).hexdigest()
    if _pushed.get(name) == digest:
        return
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as t:
        for fname, data in (("scope.yaml", scope), ("active_project", active), ("temp_allow.json", temp)):
            ti = tarfile.TarInfo(fname)
            ti.size, ti.mode, ti.mtime = len(data), 0o644, int(time.time())
            t.addfile(ti, io.BytesIO(data))
    code, out = await _ssh(host, f"tar -xf - -C {REMOTE}/scope", stdin=buf.getvalue(), timeout=30)
    if code == 0:
        _pushed[name] = digest
        status.setdefault(name, {})["scope_pushed"] = store.now()
    else:
        status.setdefault(name, {})["error"] = f"scope push failed: {out.decode(errors='replace')[:200]}"


async def push_scope_now() -> None:
    """After the user approves or removes a temporary allowance: send it to every worker at once."""
    for name, host in WORKERS.items():
        try:
            await push_scope(name, host)
        except Exception:
            pass


async def pull_evidence(name: str, host: str) -> int:
    """Files that changed since the last pull and have been quiet for 20 s (finished), as one tar stream."""
    cmd = (f"cd {REMOTE}/workspace && T=$(date -d '20 seconds ago' +%s) && touch -a .last-pull && "
           f"sudo find evidence samples -type f -newer .last-pull ! -newermt @$T -print0 2>/dev/null | "
           f"sudo tar --null -czf - -T - 2>/dev/null; touch -d @$T .last-pull")
    code, data = await _ssh(host, cmd, timeout=600)
    if code != 0 or len(data) < 30:
        return 0
    n = 0
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        for m in t.getmembers():
            if not m.isfile():
                continue
            parts = pathlib.PurePosixPath(m.name).parts
            if len(parts) < 3 or parts[0] not in ("evidence", "samples") or ".." in parts:
                continue
            # evidence/<project>/<rest>  ->  evidence/<project>/worker-<name>/<rest>
            rel = pathlib.Path(parts[0], parts[1], f"worker-{name}", *parts[2:])
            dest = (store.WORKSPACE / rel).resolve()
            if store.WORKSPACE.resolve() not in dest.parents:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            src = t.extractfile(m)
            if src is None:
                continue
            with open(dest, "wb") as f:
                shutil.copyfileobj(src, f)
            os.utime(dest, (time.time() - 60, time.time() - 60))  # finished files: hash them on the next scan
            n += 1
    if n:
        status.setdefault(name, {})["last_pull"] = f"{store.now()} ({n} files)"
    return n


async def pull_neighbours(name: str, host: str) -> None:
    """The worker's MAC <-> IP table, copied next to the scope file: the PC's Kali uses it to block excluded MACs."""
    code, data = await _ssh(host, "docker exec scopelab-kali-lan cat /run/seclab/neighbors.json", timeout=20)
    if code != 0 or not data.strip().startswith(b"{"):
        return
    dest = store.SCOPE_DIR / "neighbors.json"
    try:
        if dest.exists() and dest.read_bytes() == data:
            return
        tmp = store.SCOPE_DIR / ".neighbors.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, dest)
    except OSError:
        pass


async def sync_loop() -> None:
    while True:
        for name, host in WORKERS.items():
            try:
                await push_scope(name, host)
                await pull_evidence(name, host)
                await pull_neighbours(name, host)
                status.setdefault(name, {})["reachable"] = True
            except Exception as e:
                status.setdefault(name, {}).update(reachable=False, error=str(e)[:200])
        await asyncio.sleep(10)
