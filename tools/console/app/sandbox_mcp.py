"""ScopeLab sandbox tools (scopelab-sandbox): run a sample for real, in the isolated Hyper-V VM, and bring back what it did.

The VM ("ScopeLab Sandbox", set up by vms/sandbox) sits on a host-only switch: no internet, no LAN. Inside it each
sample runs as an unprivileged user in a network namespace whose only neighbour is a fake internet (INetSim + a
fake DNS), under strace, with traffic captured. Results land in /workspace/evidence/<project>/sandbox/<run>/,
hashed and listed under Files. Never run samples anywhere else.
"""

from __future__ import annotations

import asyncio
import contextvars
import os
import pathlib
import shutil
import tarfile
import time

from mcp.server.mcpserver import Context, MCPServer

import store
import scope as scopelib

HOST = os.environ.get("SCOPELAB_SANDBOX_HOST", "10.250.0.10")
KEY_SRC = pathlib.Path(os.environ.get("SCOPELAB_SANDBOX_KEY", "/run/seclab/keys/sandbox_ed25519"))
KNOWN_SRC = pathlib.Path(os.environ.get("SCOPELAB_SANDBOX_KNOWN_HOSTS", "/run/seclab/keys/sandbox_known_hosts"))
CLIENT: contextvars.ContextVar[str] = contextvars.ContextVar("scopelab_sandbox_client", default="?")
_lock = asyncio.Lock()  # one sample at a time: runs share the VM

mcp = MCPServer(
    name="scopelab-sandbox",
    version="0.1.0",
    instructions=(
        "Runs a sample for real in the isolated sandbox VM (Linux x86-64, with ARM/MIPS/other ELF binaries run "
        "through QEMU; no Windows programs). It has no internet and no LAN: DNS answers every name with a fake "
        "internet (INetSim) that logs what the sample asked for. Use it after static analysis (file_triage, Ghidra), "
        "when you need to see behaviour. Results: syscalls, programs started, network attempts, DNS names, files "
        "dropped (zipped, password 'infected'), traffic capture. Record what you learn as findings."
    ),
)


def who(ctx: Context | None) -> str:
    try:
        return ctx.request_context.request.scope.get("scopelab_client", "?")
    except Exception:
        return CLIENT.get()


def _keyfiles() -> tuple[str, str]:
    """ssh refuses a key that others can read, and the Windows bind mount shows 0777: use private copies."""
    d = pathlib.Path("/tmp/scopelab-ssh")
    d.mkdir(mode=0o700, exist_ok=True)
    key, known = d / "key", d / "known_hosts"
    if not key.exists():
        shutil.copyfile(KEY_SRC, key)
        os.chmod(key, 0o600)
    if KNOWN_SRC.exists():
        shutil.copyfile(KNOWN_SRC, known)
    return str(key), str(known)


def _ssh_opts() -> list[str]:
    key, known = _keyfiles()
    return ["-i", key, "-o", f"UserKnownHostsFile={known}", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
            "-o", "ConnectTimeout=8", "-o", "LogLevel=ERROR"]


async def _run(*argv: str, timeout: float) -> tuple[int, str]:
    p = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    try:
        out, _ = await asyncio.wait_for(p.communicate(), timeout)
    except asyncio.TimeoutError:
        p.kill()
        return 124, "timed out"
    return p.returncode or 0, out.decode("utf-8", errors="replace")


async def _ssh(cmd: str, timeout: float = 60) -> tuple[int, str]:
    return await _run("ssh", *_ssh_opts(), f"analyst@{HOST}", cmd, timeout=timeout)


def _tar_rootfs(root: pathlib.Path, dest: pathlib.Path) -> None:
    """Pack a device root file system: regular files, folders and links only (no device nodes or FIFOs)."""
    def keep(ti: tarfile.TarInfo):
        return ti if (ti.isfile() or ti.isdir() or ti.issym() or ti.islnk()) else None
    with tarfile.open(dest, "w:gz", compresslevel=3) as t:
        t.add(root, arcname=".", filter=keep)


def _workspace_file(path: str) -> pathlib.Path | None:
    p = pathlib.Path(path)
    p = (p if p.is_absolute() else store.WORKSPACE / p).resolve()
    try:
        p.relative_to(store.WORKSPACE.resolve())
    except ValueError:
        return None
    return p if p.is_file() else None


@mcp.tool(structured_output=False)
async def sandbox_status() -> str:
    """Whether the sandbox VM is up and ready, and its last runs."""
    code, out = await _ssh("test -f /etc/seclab-ready && echo ready; systemctl is-active seclab-netns dnsmasq inetsim "
                           "| tr '\\n' ' '; echo; ls -1t /srv/results/*.tar.gz 2>/dev/null | head -5", timeout=20)
    if code != 0:
        return ("The sandbox VM is not reachable (it may be off). Start it in Hyper-V Manager ('ScopeLab Sandbox'), "
                f"or ask the user to. Details: {out.strip()[:200]}")
    return out.strip()


@mcp.tool(structured_output=False)
async def sandbox_run(ctx: Context, path: str, timeout_seconds: int = 60, args: str = "", rootfs: str = "") -> str:
    """Run a file from /workspace (e.g. /workspace/samples/<project>/sample.elf) in the isolated sandbox VM for up to
    timeout_seconds (10-600), with optional command-line args. For a program from a firmware image, give rootfs:
    the extracted root folder (from firmware_extract's report), so it runs with the device's own libraries.
    Returns the behaviour summary; the full results (strace per process, pcap, DNS and fake-service logs,
    dropped files) are saved as evidence."""
    src = _workspace_file(path)
    if not src:
        return f"{path} is not a file under /workspace."
    root_dir = None
    if rootfs:
        rp = pathlib.Path(rootfs)
        rp = (rp if rp.is_absolute() else store.WORKSPACE / rp).resolve()
        if not rp.is_dir() or store.WORKSPACE.resolve() not in rp.parents:
            return f"{rootfs} is not a folder under /workspace."
        root_dir = rp
    timeout_seconds = max(10, min(int(timeout_seconds), 600))
    with store.db() as con:
        proj = store.project(con)
    slug = store.slug(proj)
    async with _lock:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        remote = f"/srv/inbox/{stamp}-{src.name.replace(' ', '_')}"
        code, out = await _run("scp", *_ssh_opts(), "-q", str(src), f"analyst@{HOST}:{remote}", timeout=120)
        if code != 0:
            return f"Could not copy the file into the sandbox (is the VM running?): {out.strip()[:300]}"
        quoted_args = " ".join("'" + a.replace("'", "'\\''") + "'" for a in args.split()) if args.strip() else ""
        rootfs_opt = ""
        if root_dir:
            tar_local = pathlib.Path(f"/tmp/rootfs-{stamp}.tar.gz")
            await asyncio.to_thread(_tar_rootfs, root_dir, tar_local)
            remote_tar = f"/srv/inbox/{stamp}-rootfs.tar.gz"
            code, out = await _run("scp", *_ssh_opts(), "-q", str(tar_local), f"analyst@{HOST}:{remote_tar}", timeout=600)
            tar_local.unlink(missing_ok=True)
            if code != 0:
                return f"Could not copy the root file system into the sandbox: {out.strip()[:300]}"
            rootfs_opt = f"--rootfs '{remote_tar}'"
        code, out = await _ssh(f"sudo detonate {rootfs_opt} '{remote}' {timeout_seconds} {quoted_args}; rm -f '{remote}'",
                               timeout=timeout_seconds + 300)
        archive = out.strip().splitlines()[-1] if out.strip() else ""
        if not archive.endswith(".tar.gz"):
            return f"The run did not complete: {out.strip()[-500:]}"
        dest_dir = store.WORKSPACE / "evidence" / slug / "sandbox"
        dest_dir.mkdir(parents=True, exist_ok=True)
        local_tar = dest_dir / pathlib.Path(archive).name
        code, out2 = await _run("scp", *_ssh_opts(), "-q", f"analyst@{HOST}:{archive}", str(local_tar), timeout=300)
        if code != 0:
            return f"The run finished but its results couldn't be copied back: {out2.strip()[:300]}"
        await _ssh(f"sudo rm -rf '{archive}' '{archive[:-7]}'", timeout=30)
    run_dir = dest_dir / local_tar.name[:-7]
    with tarfile.open(local_tar) as t:
        t.extractall(dest_dir, filter="data")
    summary = (run_dir / "summary.txt").read_text(encoding="utf-8", errors="replace") if (run_dir / "summary.txt").exists() else ""
    with store.db() as con:
        store.register_file(con, local_tar, "sandbox", who(ctx), proj, f"sandbox run of {src.name}")
        for f in sorted(run_dir.rglob("*")):
            if f.is_file():
                store.register_file(con, f, "sandbox", who(ctx), proj, f"sandbox run of {src.name}")
        store.event(con, who(ctx), "sandbox", f"Ran {src.name} in the sandbox for up to {timeout_seconds}s",
                    {"file": str(src), "results": str(run_dir)}, proj=proj)
    stdout = (run_dir / "stdout.txt").read_text(encoding="utf-8", errors="replace")[:3000] if (run_dir / "stdout.txt").exists() else ""
    rel = run_dir.relative_to(store.WORKSPACE)
    return (f"{summary}\n--- what it printed (first 3000 characters)\n{stdout}\n"
            f"Full results: /workspace/{rel} (on the computer: {scopelib.host_path('workspace', str(rel))}): "
            "strace.<pid> per process, traffic.pcap (use kali__pcap_analyze), dns.log, inetsim.log, "
            "dropped/dropped-files.zip (password 'infected').")
