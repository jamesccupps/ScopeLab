"""The ScopeLab console's web API (127.0.0.1:3090). Only you, signed in with your passphrase, can use it.

Writes the scope file, takes uploads (hashed on arrival), and shows everything the tools and models did.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import shutil
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

import chat
import findings_mcp
import keys
import localmodels
import scope_edit
import store
import workers
from store import FINDING_SELECT, SEVERITIES, SEVERITY_ORDER, STATUSES, WORKSPACE, db, now, project, rows

PORT = int(os.environ.get("SCOPELAB_CONSOLE_PORT", "3090"))
KALI_URL = os.environ.get("SCOPELAB_KALI_URL", "http://kali:8101")
KALI_TOKEN = os.environ.get("SCOPELAB_TOKEN_CONSOLE", "")
STATIC_DIR = pathlib.Path(os.environ.get("SCOPELAB_STATIC", "/app/static"))
LIBRECHAT_URL = os.environ.get("SCOPELAB_LIBRECHAT_URL", "http://localhost:3080")
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
ALLOWED_ORIGINS = {f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}
# Other addresses the console is reached at, e.g. over the user's tailnet through Tailscale Serve (tailnet only):
# SCOPELAB_CONSOLE_URLS=https://my-pc.tail1234.ts.net:3090 (comma-separated). The console itself still
# listens only on 127.0.0.1; Tailscale Serve passes those requests on to it.
TAILNET_HOSTS: set[str] = set()
for _u in [u.strip() for u in os.environ.get("SCOPELAB_CONSOLE_URLS", "").split(",") if u.strip()]:
    _p = urlsplit(_u)
    if _p.scheme in ("http", "https") and _p.netloc:
        ALLOWED_HOSTS.add(_p.netloc.lower())
        ALLOWED_ORIGINS.add(f"{_p.scheme}://{_p.netloc.lower()}")
        TAILNET_HOSTS.add(_p.netloc.lower())
# Which tailnet devices may use those addresses (their Tailscale IPv4 and IPv6 addresses): requests that come in
# through them from anywhere else are turned away before anything else happens. Empty: none may.
TAILNET_DEVICES = {a.strip().lower() for a in os.environ.get("SCOPELAB_CONSOLE_TAILNET_DEVICES", "").split(",") if a.strip()}


def _tailnet_client(headers: dict) -> str:
    """The tailnet address a request through Tailscale Serve came from: the last X-Forwarded-For entry, which
    Tailscale adds itself (anything a client put before it is ignored)."""
    xff = headers.get("x-forwarded-for", "")
    return xff.split(",")[-1].strip().lower() if xff else ""
COOKIE = "scopelab_session"
SESSION_DAYS = 14
ACTOR = "you (console)"


# --- kali ------------------------------------------------------------------------------------------


def _kali_sync(method: str, path: str, body: dict | None = None, timeout: float = 30, base: str | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request((base or KALI_URL) + path, data=data, method=method, headers={
        "Authorization": f"Bearer {KALI_TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return {"error": json.loads(e.read().decode()).get("error", str(e)), "status": e.code}
        except ValueError:
            return {"error": str(e), "status": e.code}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"error": f"Kali container not reachable: {e}", "status": 503}


async def kali(method: str, path: str, body: dict | None = None, timeout: float = 30, base: str | None = None) -> dict:
    return await asyncio.to_thread(_kali_sync, method, path, body, timeout, base)


def worker_bases() -> dict[str, str]:
    return {name: f"http://{host}:8101" for name, host in workers.WORKERS.items()}


async def all_jobs() -> list[dict]:
    """Jobs from the PC's Kali and from every worker (tagged with where they ran)."""
    results = await asyncio.gather(kali("GET", "/api/jobs", timeout=10),
                                   *(kali("GET", "/api/jobs", timeout=10, base=b) for b in worker_bases().values()))
    jobs = []
    for where, res in zip(["pc", *worker_bases().keys()], results):
        for j in res.get("jobs", []):
            jobs.append({**j, "worker": where})
    return sorted(jobs, key=lambda j: j.get("started") or "", reverse=True)


# --- auth ------------------------------------------------------------------------------------------


def _hash_pass(passphrase: str, salt: bytes) -> str:
    return base64.b64encode(hashlib.scrypt(passphrase.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26)).decode()


def _session_ok(request: Request) -> bool:
    token = request.cookies.get(COOKIE, "")
    if not token:
        return False
    th = hashlib.sha256(token.encode()).hexdigest()
    with db() as con:
        row = con.execute("SELECT last_seen FROM sessions WHERE token_hash=?", (th,)).fetchone()
        if not row:
            return False
        con.execute("DELETE FROM sessions WHERE last_seen < datetime('now', ?)", (f"-{SESSION_DAYS} days",))
        con.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now(), th))
    return True


def _new_session(resp: Response) -> None:
    token = secrets.token_urlsafe(32)
    with db() as con:
        t = now()
        con.execute("INSERT INTO sessions(token_hash, created, last_seen) VALUES(?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), t, t))
    resp.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, samesite="strict", path="/")


async def auth_state(request: Request):
    with db() as con:
        has = con.execute("SELECT 1 FROM auth WHERE id=1").fetchone() is not None
    return JSONResponse({"setup_needed": not has, "signed_in": has and _session_ok(request)})


async def auth_setup(request: Request):
    body = await request.json()
    pw = str(body.get("passphrase", ""))
    if len(pw) < 10:
        return JSONResponse({"error": "Use at least 10 characters."}, 400)
    with db() as con:
        if con.execute("SELECT 1 FROM auth WHERE id=1").fetchone():
            return JSONResponse({"error": "A passphrase is already set."}, 409)
        salt = secrets.token_bytes(16)
        con.execute("INSERT INTO auth(id, pass_hash, salt, created) VALUES(1,?,?,?)", (_hash_pass(pw, salt), base64.b64encode(salt).decode(), now()))
        store.event(con, ACTOR, "auth", "Console passphrase set")
    resp = JSONResponse({"ok": True})
    _new_session(resp)
    return resp


_failed_logins: list[float] = []


async def auth_login(request: Request):
    import time
    body = await request.json()
    recent = [t for t in _failed_logins if time.time() - t < 300]
    _failed_logins[:] = recent
    if len(recent) >= 8:
        return JSONResponse({"error": "Too many attempts; wait a few minutes."}, 429)
    with db() as con:
        row = con.execute("SELECT pass_hash, salt FROM auth WHERE id=1").fetchone()
    if not row:
        return JSONResponse({"error": "Set a passphrase first."}, 400)
    given = _hash_pass(str(body.get("passphrase", "")), base64.b64decode(row["salt"]))
    if not hmac.compare_digest(given, row["pass_hash"]):
        _failed_logins.append(time.time())
        with db() as con:
            store.event(con, "unknown", "auth", "Failed console sign-in")
        return JSONResponse({"error": "Wrong passphrase."}, 401)
    resp = JSONResponse({"ok": True})
    _new_session(resp)
    with db() as con:
        store.event(con, ACTOR, "auth", "Signed in to the console")
    return resp


async def auth_logout(request: Request):
    token = request.cookies.get(COOKIE, "")
    with db() as con:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(token.encode()).hexdigest(),))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


# --- helpers ---------------------------------------------------------------------------------------


def err(msg: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status)


async def body_of(request: Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def summarize_audit(e: dict) -> str:
    ev = e.get("event")
    if ev == "job_start":
        argv = e.get("argv") or []
        return f"Ran {e.get('tool')}: " + " ".join(str(a) for a in argv)[:300]
    if ev == "job_end":
        return f"{e.get('tool')} finished: exit {e.get('exit')} after {e.get('seconds')} s" + (f" ({e['note']})" if e.get("note") else "")
    if ev == "refused":
        return f"Refused {e.get('tool')}: " + "; ".join(e.get("reasons") or [])
    if ev == "job_cancel":
        return f"Cancelled job {e.get('job')}"
    if ev == "start_failed":
        return f"{e.get('tool')} could not start: {e.get('error')}"
    return ev or "event"


def _scan(skip: set[str]) -> None:
    with db() as con:
        store.scan_workspace(con, skip)


async def running_outputs() -> set[str]:
    data = await kali("GET", "/api/jobs", timeout=10)  # worker files arrive only once finished
    out: set[str] = set()
    for j in data.get("jobs", []):
        if j.get("running"):
            out.add(j["output"])
            out.update(j.get("files") or [])
    return out


def file_path(fid: int) -> tuple[dict | None, pathlib.Path | None]:
    with db() as con:
        row = con.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
    if not row:
        return None, None
    p = (WORKSPACE / row["path"]).resolve()
    try:
        p.relative_to(WORKSPACE.resolve())
    except ValueError:
        return dict(row), None
    return dict(row), p


# --- projects and overview ---------------------------------------------------------------------------


async def projects_list(request: Request):
    with db() as con:
        active = project(con)
        data = rows(con.execute(
            "SELECT p.*, (SELECT COUNT(*) FROM assets a WHERE a.project=p.name) assets,"
            " (SELECT COUNT(*) FROM findings f WHERE f.project=p.name AND f.status NOT IN ('false_positive','fixed')) open_findings,"
            " (SELECT COUNT(*) FROM files x WHERE x.project=p.name) files"
            " FROM projects p ORDER BY p.updated DESC"))
    return JSONResponse({"active": active, "projects": data})


async def projects_activate(request: Request):
    b = await body_of(request)
    with db() as con:
        try:
            name, existed = store.set_project(con, str(b.get("name", "")), str(b.get("description", "")))
        except ValueError as e:
            return err(str(e))
        store.log_change(con, ACTOR, "project_set", name)
        store.event(con, ACTOR, "project", f"{'Switched to' if existed else 'Started'} project {name}", proj=name)
    return JSONResponse({"active": name, "created": not existed})


async def overview(request: Request):
    with db() as con:
        p = project(con)
        desc = con.execute("SELECT description FROM projects WHERE name=?", (p,)).fetchone()
        sev = {r["severity"]: r["n"] for r in con.execute(
            "SELECT severity, COUNT(*) n FROM findings WHERE project=? AND status NOT IN ('false_positive','fixed') GROUP BY severity", (p,))}
        status = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM findings WHERE project=? GROUP BY status", (p,))}
        counts = {
            "assets": con.execute("SELECT COUNT(*) FROM assets WHERE project=?", (p,)).fetchone()[0],
            "services": con.execute("SELECT COUNT(*) FROM services s JOIN assets a ON a.id=s.asset_id WHERE a.project=?", (p,)).fetchone()[0],
            "files": con.execute("SELECT COUNT(*) FROM files WHERE project=?", (p,)).fetchone()[0],
            "handoffs_waiting": con.execute("SELECT COUNT(*) FROM handoffs WHERE project=? AND answer IS NULL", (p,)).fetchone()[0],
        }
        notes = rows(con.execute("SELECT * FROM notes WHERE project=? ORDER BY id DESC LIMIT 5", (p,)))
        top = rows(con.execute(FINDING_SELECT + " WHERE f.project=? AND f.status NOT IN ('false_positive','fixed') ORDER BY"
                               + SEVERITY_ORDER + ", f.id DESC LIMIT 6", (p,)))
    status_k, jobs_all = await asyncio.gather(kali("GET", "/api/status", timeout=8), all_jobs())
    jobs = {"jobs": jobs_all}
    return JSONResponse({
        "project": p, "description": desc["description"] if desc else "", "severity": sev, "status": status,
        "counts": counts, "notes": notes, "top_findings": top,
        "kali": status_k, "workers": workers.status, "jobs": [j for j in jobs.get("jobs", []) if j.get("project") == store.slug(p)][:8],
        "timeline": (await build_timeline(p, 15)),
    })


# --- scope ---------------------------------------------------------------------------------------------


async def scope_get(request: Request):
    try:
        data = await asyncio.to_thread(scope_edit.describe)
    except ValueError as e:
        return err(str(e), 500)
    bases = worker_bases()
    results = await asyncio.gather(kali("GET", "/api/status", timeout=8), *(kali("GET", "/api/status", timeout=8, base=b) for b in bases.values()))
    data["kali"] = results[0]
    data["workers"] = dict(zip(bases.keys(), results[1:]))
    data["temporary"] = scope_edit.temp_list()
    return JSONResponse(data)


async def scope_add(request: Request):
    b = await body_of(request)
    if not b.get("confirm") and not b.get("exclude"):
        return err("Confirm that you own the target or are authorized to test it.")
    try:
        entry = scope_edit.add(str(b.get("target", "")), str(b.get("note", "")), str(b.get("until", "") or ""),
                               bool(b.get("exclude")), ACTOR, str(b.get("mac", "") or ""))
    except ValueError as e:
        return err(str(e))
    with db() as con:
        what = "exclusion" if b.get("exclude") else "target"
        store.event(con, ACTOR, "scope", f"Added {what} {entry['target']}", {"entry": entry, "exclude": bool(b.get("exclude"))})
    return JSONResponse({"ok": True, "entry": entry})


async def scope_requests(request: Request):
    with db() as con:
        pending = scope_edit.requests_pending(con)
    return JSONResponse({"pending": pending, "temporary": scope_edit.temp_list()})


async def scope_request_decide(request: Request):
    """The user's Approve or Deny on a model's request for a temporary allowance."""
    b = await body_of(request)
    approve = bool(b.get("approve"))
    try:
        with db() as con:
            r = scope_edit.request_decide(con, request.path_params["rid"], approve, b.get("minutes"), ACTOR)
            what = f"{r['value']}{' for ' + r['device'] if r.get('device') else ''} ({scope_edit.TEMP_KINDS[r['kind']]})"
            store.event(con, ACTOR, "scope", (f"Approved {what} for {int(b.get('minutes') or r['minutes'])} min" if approve
                                              else f"Denied {what}") + f", asked by {r['actor']}", {"request": r})
    except ValueError as e:
        return err(str(e))
    if approve:
        asyncio.create_task(workers.push_scope_now())
    return JSONResponse({"ok": True, "request": r})


async def scope_temp_add(request: Request):
    b = await body_of(request)
    kind = str(b.get("kind") or "target")
    if kind == "target" and not b.get("confirm"):
        return err("Confirm that you own the target or are authorized to test it.")
    try:
        entry = scope_edit.temp_add(str(b.get("value", "")), kind, int(b.get("minutes") or 60), str(b.get("reason", "")), ACTOR,
                                    str(b.get("device", "") or ""))
    except ValueError as e:
        return err(str(e))
    with db() as con:
        store.event(con, ACTOR, "scope", f"Allowed {entry['value']} ({scope_edit.TEMP_KINDS[kind]}) for {entry['minutes']} min",
                    {"entry": entry})
    asyncio.create_task(workers.push_scope_now())
    return JSONResponse({"ok": True, "entry": entry})


async def scope_temp_remove(request: Request):
    b = await body_of(request)
    hit = scope_edit.temp_remove(str(b.get("id", "")))
    if not hit:
        return err("That allowance has already ended or was removed.", 404)
    with db() as con:
        store.event(con, ACTOR, "scope", f"Ended the temporary allowance for {hit['value']} early", {"entry": hit})
    asyncio.create_task(workers.push_scope_now())
    return JSONResponse({"ok": True})


async def vendor_secrets(request: Request):
    import web_mcp
    return JSONResponse({"secrets": await asyncio.to_thread(web_mcp.secret_names)})


async def vendor_secret_set(request: Request):
    import web_mcp
    b = await body_of(request)
    try:
        saved = web_mcp.secret_set(str(b.get("name", "")), str(b.get("domain", "")), str(b.get("value", "")))
    except (ValueError, RuntimeError) as e:
        return err(str(e))
    with db() as con:
        store.event(con, ACTOR, "settings", f"Saved the vendor secret {saved['name']} for {saved['domain']} (ends {saved['last4']})",
                    {"name": saved["name"], "domain": saved["domain"]})
    return JSONResponse({"ok": True, **saved})


async def vendor_secret_delete(request: Request):
    import web_mcp
    b = await body_of(request)
    name = str(b.get("name", ""))
    if not web_mcp.secret_delete(name):
        return err("No such vendor secret.", 404)
    with db() as con:
        store.event(con, ACTOR, "settings", f"Removed the vendor secret {name}", {"name": name})
    return JSONResponse({"ok": True})


async def scope_remove(request: Request):
    b = await body_of(request)
    target = str(b.get("target", ""))
    try:
        removed = scope_edit.remove(target, bool(b.get("exclude")))
    except ValueError as e:
        return err(str(e))
    if not removed:
        return err(f"{target} is not listed.", 404)
    with db() as con:
        store.event(con, ACTOR, "scope", f"Removed {'exclusion' if b.get('exclude') else 'target'} {target}", {"target": target})
    return JSONResponse({"ok": True})


# --- files ---------------------------------------------------------------------------------------------


async def files_list(request: Request):
    skip = await running_outputs()
    await asyncio.to_thread(_scan, skip)
    with db() as con:
        p = request.query_params.get("project") or project(con)
        data = rows(con.execute("SELECT * FROM files WHERE project=? ORDER BY added DESC", (p,)))
    return JSONResponse({"project": p, "files": data})


def _safe_name(name: str) -> str:
    name = pathlib.PurePath(name.replace("\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._ ()-]+", "_", name).strip(" .") or "upload"
    return name[:150]


async def files_upload(request: Request):
    form = await request.form(max_files=50, max_part_size=4 * 1024 * 1024)
    note = str(form.get("note") or "")
    saved = []
    with db() as con:
        p = project(con)
        dest = WORKSPACE / "samples" / store.slug(p)
        dest.mkdir(parents=True, exist_ok=True)
        os.chmod(dest, 0o1777)
        for _, item in form.multi_items():
            if not hasattr(item, "filename") or not item.filename:
                continue
            name = _safe_name(item.filename)
            target = dest / name
            stem, suffix, n = target.stem, target.suffix, 2
            while target.exists():
                target = dest / f"{stem}-{n}{suffix}"
                n += 1
            with open(target, "wb") as out:
                await asyncio.to_thread(shutil.copyfileobj, item.file, out, 1 << 20)
            os.chmod(target, 0o644)
            fid = store.register_file(con, target, "upload", ACTOR, p, note)
            row = dict(con.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone())
            store.event(con, ACTOR, "file", f"Uploaded {row['name']} ({row['size']} bytes, sha256 {row['sha256'][:16]}...)",
                        {"file_id": fid, "sha256": row["sha256"], "original_name": item.filename})
            saved.append(row)
        await form.close()
    return JSONResponse({"files": saved})


async def file_content(request: Request):
    row, p = file_path(int(request.path_params["fid"]))
    if not row or not p or not p.is_file():
        return err("File not found.", 404)
    mode = request.query_params.get("mode", "text")
    offset = max(0, int(request.query_params.get("offset", "0")))
    if mode == "download":
        return FileResponse(p, filename=row["name"], media_type="application/octet-stream")
    size = p.stat().st_size
    with open(p, "rb") as f:
        f.seek(offset)
        chunk = f.read(4096 if mode == "hex" else 512 * 1024)
    if mode == "hex":
        lines = []
        for i in range(0, len(chunk), 16):
            part = chunk[i:i + 16]
            hexs = " ".join(f"{b:02x}" for b in part)
            text = "".join(chr(b) if 32 <= b < 127 else "." for b in part)
            lines.append(f"{offset + i:08x}  {hexs:<47}  {text}")
        return JSONResponse({"mode": "hex", "offset": offset, "size": size, "text": "\n".join(lines)})
    binary = b"\0" in chunk[:8192]
    return JSONResponse({"mode": "text", "size": size, "binary": binary, "truncated": size > offset + len(chunk),
                         "text": "" if binary else chunk.decode("utf-8", errors="replace")})


async def file_verify(request: Request):
    row, p = file_path(int(request.path_params["fid"]))
    if not row or not p:
        return err("File not found.", 404)
    if not p.is_file():
        ok, size, sha = False, None, None
    else:
        size, sha, _ = await asyncio.to_thread(store.hash_file, p)
        ok = sha == row["sha256"]
    with db() as con:
        con.execute("UPDATE files SET verified=?, verified_ok=? WHERE id=?", (now(), int(ok), row["id"]))
        store.event(con, ACTOR, "verify", f"{'Verified' if ok else 'CHANGED OR MISSING:'} {row['name']}",
                    {"file_id": row["id"], "recorded_sha256": row["sha256"], "current_sha256": sha}, proj=row["project"])
    return JSONResponse({"ok": ok, "recorded": row["sha256"], "current": sha, "size": size})


async def file_analyze(request: Request):
    row, p = file_path(int(request.path_params["fid"]))
    if not row or not p or not p.is_file():
        return err("File not found.", 404)
    b = await body_of(request)
    kind = b.get("kind", "triage")
    if kind == "pcap":
        args = {"path": str(p), "view": b.get("view", "overview"), "display_filter": str(b.get("filter", ""))}
        tool = "pcap_analyze"
    else:
        args, tool = {"path": str(p)}, "file_triage"
    res = await kali("POST", "/api/run", {"tool": tool, "args": {**args, "wait_seconds": 60}}, timeout=120)
    with db() as con:
        store.event(con, ACTOR, "analysis", f"Started {tool} on {row['name']}", {"file_id": row["id"], "args": args}, proj=row["project"])
    return JSONResponse(res, 200 if "text" in res else 502)


async def file_note(request: Request):
    b = await body_of(request)
    fid = int(request.path_params["fid"])
    with db() as con:
        con.execute("UPDATE files SET note=? WHERE id=?", (str(b.get("note", ""))[:2000], fid))
    return JSONResponse({"ok": True})


# --- findings, assets, notes ---------------------------------------------------------------------------


async def findings_list(request: Request):
    q = request.query_params
    with db() as con:
        sql, params = FINDING_SELECT + " WHERE f.project=?", [project(con)]
        for key, col in (("severity", "f.severity"), ("status", "f.status")):
            if q.get(key):
                sql += f" AND {col}=?"
                params.append(q[key])
        if q.get("q"):
            sql += " AND (f.title LIKE ? OR f.description LIKE ? OR f.cve LIKE ? OR a.address LIKE ?)"
            params += [f"%{q['q']}%"] * 4
        data = rows(con.execute(sql + " ORDER BY" + SEVERITY_ORDER + ", f.id DESC", params))
    return JSONResponse({"findings": data})


async def finding_get(request: Request):
    fid = int(request.path_params["fid"])
    with db() as con:
        r = con.execute(FINDING_SELECT + " WHERE f.id=?", (fid,)).fetchone()
        if not r:
            return err("No such finding.", 404)
        notes = rows(con.execute("SELECT * FROM notes WHERE finding_id=? ORDER BY id", (fid,)))
        history = rows(con.execute("SELECT * FROM changes WHERE tool IN ('record_finding','update_finding') AND detail LIKE ? ORDER BY id",
                                   (f"#{fid} %",)))
    return JSONResponse({"finding": dict(r), "notes": notes, "history": history})


async def finding_update(request: Request):
    fid = int(request.path_params["fid"])
    b = await body_of(request)
    token = findings_mcp.CLIENT.set(ACTOR)
    try:
        cvss = b.get("cvss")
        msg = findings_mcp.update_finding(None, fid, status=str(b.get("status", "")), severity=str(b.get("severity", "")),
                                          description=str(b.get("description", "")), add_evidence=str(b.get("add_evidence", "")),
                                          recommendation=str(b.get("recommendation", "")), cve=str(b.get("cve", "")),
                                          cvss=float(cvss) if cvss not in (None, "") else None)
        if b.get("title"):
            with db() as con:
                con.execute("UPDATE findings SET title=?, updated=? WHERE id=?", (str(b["title"])[:300], now(), fid))
                store.log_change(con, ACTOR, "update_finding", f"#{fid} title")
    finally:
        findings_mcp.CLIENT.reset(token)
    return JSONResponse({"message": msg})


async def finding_create(request: Request):
    b = await body_of(request)
    token = findings_mcp.CLIENT.set(ACTOR)
    try:
        msg = findings_mcp.record_finding(None, str(b.get("title", "")).strip() or "Untitled finding", str(b.get("severity", "info")),
                                          str(b.get("description", "")), address=str(b.get("address", "")),
                                          port=int(b.get("port") or 0), protocol=str(b.get("protocol") or "tcp"),
                                          status=str(b.get("status", "suspected")), evidence=str(b.get("evidence", "")),
                                          cve=str(b.get("cve", "")), recommendation=str(b.get("recommendation", "")), source=ACTOR)
    finally:
        findings_mcp.CLIENT.reset(token)
    return JSONResponse({"message": msg}, 200 if msg.startswith("Finding #") else 400)


async def note_add(request: Request):
    b = await body_of(request)
    if not str(b.get("text", "")).strip():
        return err("Write something first.")
    token = findings_mcp.CLIENT.set(ACTOR)
    try:
        msg = findings_mcp.add_note(None, str(b["text"]), address=str(b.get("address", "")),
                                    finding_id=int(b.get("finding_id") or 0), source=ACTOR)
    finally:
        findings_mcp.CLIENT.reset(token)
    return JSONResponse({"message": msg})


async def assets_list(request: Request):
    with db() as con:
        data = rows(con.execute(
            "SELECT a.*, (SELECT COUNT(*) FROM services s WHERE s.asset_id=a.id) services,"
            " (SELECT COUNT(*) FROM findings f WHERE f.asset_id=a.id AND f.status NOT IN ('false_positive','fixed')) open_findings,"
            " (SELECT MIN(CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 WHEN 'low' THEN 3 ELSE 4 END)"
            "  FROM findings f WHERE f.asset_id=a.id AND f.status NOT IN ('false_positive','fixed')) worst"
            " FROM assets a WHERE a.project=? ORDER BY a.address", (project(con),)))
    return JSONResponse({"assets": data})


async def asset_get(request: Request):
    aid = int(request.path_params["aid"])
    with db() as con:
        a = con.execute("SELECT * FROM assets WHERE id=?", (aid,)).fetchone()
        if not a:
            return err("No such asset.", 404)
        services = rows(con.execute("SELECT * FROM services WHERE asset_id=? ORDER BY protocol, port", (aid,)))
        fnd = rows(con.execute(FINDING_SELECT + " WHERE f.asset_id=? ORDER BY" + SEVERITY_ORDER + ", f.id", (aid,)))
        notes = rows(con.execute("SELECT * FROM notes WHERE asset_id=? ORDER BY id DESC", (aid,)))
    return JSONResponse({"asset": dict(a), "services": services, "findings": fnd, "notes": notes})


async def asset_update(request: Request):
    aid = int(request.path_params["aid"])
    b = await body_of(request)
    with db() as con:
        for col in ("name", "kind", "tags", "notes"):
            if col in b:
                con.execute(f"UPDATE assets SET {col}=?, updated=? WHERE id=?", (str(b[col])[:2000], now(), aid))
        store.log_change(con, ACTOR, "record_asset", f"asset {aid}")
    return JSONResponse({"ok": True})


# --- jobs, timeline, audit -----------------------------------------------------------------------------


async def jobs_list(request: Request):
    data = {"jobs": await all_jobs()}
    if request.query_params.get("all") != "1":
        with db() as con:
            p = store.slug(project(con))
        data["jobs"] = [j for j in data.get("jobs", []) if j.get("project") == p]
    return JSONResponse(data)


async def job_get(request: Request):
    jid = request.path_params["jid"]
    try:
        chars = max(1000, min(int(request.query_params.get("chars") or 200000), 400000))
    except ValueError:
        chars = 200000
    res = await kali("GET", f"/api/jobs/{jid}?chars={chars}", timeout=15)
    for name, base in worker_bases().items():
        if "error" not in res:
            break
        res = await kali("GET", f"/api/jobs/{jid}?chars={chars}", timeout=15, base=base)
        res.setdefault("worker", name)
    return JSONResponse(res)


async def job_cancel(request: Request):
    res = await kali("POST", f"/api/jobs/{request.path_params['jid']}/cancel", {}, timeout=30)
    for base in worker_bases().values():
        if "error" not in res:
            break
        res = await kali("POST", f"/api/jobs/{request.path_params['jid']}/cancel", {}, timeout=30, base=base)
    with db() as con:
        store.event(con, ACTOR, "job", f"Cancelled job {request.path_params['jid']}")
    return JSONResponse(res)


async def build_timeline(p: str, limit: int = 400, kinds: set[str] | None = None) -> list[dict]:
    items: list[dict] = []
    ps = store.slug(p)
    audits = await asyncio.gather(kali("GET", "/api/audit?tail=3000", timeout=15),
                                  *(kali("GET", "/api/audit?tail=3000", timeout=15, base=b) for b in worker_bases().values()))
    for where, audit in zip(["pc", *worker_bases().keys()], audits):
        for e in audit.get("entries", []):
            if e.get("project", "default") != ps:
                continue
            tag = "" if where == "pc" else f"[{where} worker] "
            items.append({"ts": e.get("ts"), "source": "tools", "kind": e.get("event"), "actor": e.get("client", "?"),
                          "summary": tag + summarize_audit(e), "detail": e, "ref": f"audit:{where}:{e.get('line')}"})
    with db() as con:
        for r in con.execute("SELECT * FROM events WHERE project=? ORDER BY id DESC LIMIT ?", (p, limit)):
            items.append({"ts": r["ts"], "source": "console", "kind": r["kind"], "actor": r["actor"], "summary": r["summary"],
                          "detail": json.loads(r["detail"]) if r["detail"] else None, "ref": f"event:{r['id']}"})
        for r in con.execute("SELECT * FROM changes WHERE project=? ORDER BY id DESC LIMIT ?", (p, limit)):
            items.append({"ts": r["ts"], "source": "findings", "kind": r["tool"], "actor": r["client"], "summary": f"{r['tool']}: {r['detail']}",
                          "detail": None, "ref": f"change:{r['id']}"})
    if kinds:
        items = [i for i in items if i["source"] in kinds]
    items.sort(key=lambda i: i["ts"] or "", reverse=True)
    return items[:limit]


async def timeline(request: Request):
    kinds = set(filter(None, request.query_params.get("sources", "").split(","))) or None
    with db() as con:
        p = project(con)
    return JSONResponse({"project": p, "items": await build_timeline(p, int(request.query_params.get("limit", "400")), kinds)})


async def audit_verify(request: Request):
    res = await kali("GET", "/api/audit/verify", timeout=20)
    for name, base in worker_bases().items():
        w = await kali("GET", "/api/audit/verify", timeout=20, base=base)
        res.setdefault("workers", {})[name] = w
        if not w.get("ok", False) and "error" not in w:
            res["ok"] = False
            res["reason"] = f"{name} worker: {w.get('reason')}"
    return JSONResponse(res)


# --- hand-offs and reports -----------------------------------------------------------------------------


async def handoffs_list(request: Request):
    with db() as con:
        data = rows(con.execute("SELECT * FROM handoffs WHERE project=? ORDER BY id DESC", (project(con),)))
    for h in data:
        try:
            h["prompt"] = pathlib.Path(h["prompt_path"]).read_text(encoding="utf-8") if h.get("prompt_path") else ""
        except OSError:
            h["prompt"] = ""
    return JSONResponse({"handoffs": data})


async def handoff_create(request: Request):
    b = await body_of(request)
    if not str(b.get("question", "")).strip():
        return err("Write the question first.")
    token = findings_mcp.CLIENT.set(ACTOR)
    try:
        msg = findings_mcp.handoff_prompt(None, str(b["question"]), chat=str(b.get("chat") or "Gemini"),
                                          addresses=[a for a in b.get("addresses", []) if a] or None,
                                          finding_ids=[int(x) for x in b.get("finding_ids", []) if str(x).isdigit()] or None,
                                          background=str(b.get("background", "")))
    finally:
        findings_mcp.CLIENT.reset(token)
    return JSONResponse({"message": msg})


async def handoff_answer(request: Request):
    b = await body_of(request)
    token = findings_mcp.CLIENT.set(ACTOR)
    try:
        msg = findings_mcp.record_answer(None, int(request.path_params["hid"]), str(b.get("answer", "")), str(b.get("source", "")))
    finally:
        findings_mcp.CLIENT.reset(token)
    return JSONResponse({"message": msg})


async def reports_list(request: Request):
    with db() as con:
        data = rows(con.execute("SELECT * FROM files WHERE project=? AND source='report' ORDER BY added DESC", (project(con),)))
    return JSONResponse({"reports": data})


async def report_create(request: Request):
    b = await body_of(request)
    token = findings_mcp.CLIENT.set(ACTOR)
    try:
        msg = findings_mcp.export_report(None, str(b.get("name", "")))
    finally:
        findings_mcp.CLIENT.reset(token)
    return JSONResponse({"message": msg})


async def config(request: Request):
    """What the page needs to know about this lab: the folder on the computer, the optional parts that are on,
    and the tool sources that aren't part of it."""
    import toolbridge
    return JSONResponse({"librechat_url": LIBRECHAT_URL, "severities": SEVERITIES, "statuses": STATUSES,
                         "host_dir": scope_edit.scopelib.HOST_DIR, "profiles": sorted(toolbridge.PROFILES),
                         "off": {s: toolbridge.not_set_up(s) for s in toolbridge.ALL_SOURCES if toolbridge.not_set_up(s)}})


# --- app -------------------------------------------------------------------------------------------


# /api/busy is open so the stop and update scripts (which can't sign in) can check; it says only how many things run.
OPEN_PATHS = {"/api/auth/state", "/api/auth/setup", "/api/auth/login", "/api/busy"}


def _ui_version() -> str:
    """The page's script name (Vite hashes it), so an open page can tell that a newer console was deployed."""
    try:
        m = re.search(r"assets/index-[^\"']+\.js", (STATIC_DIR / "index.html").read_text(encoding="utf-8"))
        return m.group(0) if m else ""
    except OSError:
        return ""


UI_VERSION = _ui_version()


async def models_local(request: Request):
    """The Models page: this computer, the picks for it, every model in the catalog, what Ollama has, downloads."""
    return JSONResponse(await localmodels.overview())


async def models_pull(request: Request):
    b = await request.json()
    try:
        view = localmodels.start_pull(str(b.get("model") or ""))
    except ValueError as e:
        return err(str(e))
    with db() as con:
        store.event(con, "console", "models", f"Downloading the local model {b.get('model')} into Ollama", {"model": b.get("model")})
    return JSONResponse({"ok": True, "pull": view})


async def models_delete(request: Request):
    b = await request.json()
    name = str(b.get("model") or "")
    try:
        await localmodels.delete(name)
    except (ValueError, Exception) as e:  # noqa: BLE001 - Ollama's message goes to the page
        return err(f"Couldn't delete {name}: {e}")
    with db() as con:
        store.event(con, "console", "models", f"Deleted the local model {name} from Ollama", {"model": name})
    return JSONResponse({"ok": True})


async def getting_started(request: Request):
    """The Overview's first-steps list: is there a model to use, a target in scope, a first chat?"""
    ok, _, have = await localmodels.installed()
    saved = [p for p in keys.summary() if not p.startswith("vendor:")]
    sc = scope_edit.scopelib.load()
    targets = [e for e in sc.entries if not e.startswith("exclude ")]
    with chat.db() as con:  # chat.db() makes the chat tables on a new lab
        chats = con.execute("SELECT COUNT(*) FROM chats WHERE parent IS NULL").fetchone()[0]
    return JSONResponse({"local_models": len(have), "ollama": ok, "keys": saved, "targets": len(targets), "chats": chats})


async def busy(request: Request):
    """Whether anything is working right now: chat runs and Kali jobs (counts only, no names or content)."""
    what = []
    n = sum(1 for r in chat.RUNS.values() if not r.done)
    if n:
        what.append(f"{n} chat{'s' if n != 1 else ''} working")
    try:
        jobs = sum(1 for j in await all_jobs() if j.get("running"))
    except Exception:
        jobs = 0
    if jobs:
        what.append(f"{jobs} Kali job{'s' if jobs != 1 else ''} running")
    return JSONResponse({"busy": bool(what), "what": what})


async def version(request: Request):
    return JSONResponse({"ui": UI_VERSION})


class Static(StaticFiles):
    """The page itself is never cached, so a reload always gets the newest console; the hashed assets are immutable."""

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
        return resp


class Guard:
    """Host check (blocks DNS rebinding and other containers), CSRF check, and sign-in for every /api call."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        if headers.get("host", "") not in ALLOWED_HOSTS:
            return await PlainTextResponse("Open the console at http://localhost:3090", 421)(scope, receive, send)
        if headers.get("host", "").lower() in TAILNET_HOSTS:
            client = _tailnet_client(headers)
            if not client or client not in TAILNET_DEVICES:
                return await PlainTextResponse(
                    f"This device ({client or 'unknown address'}) isn't allowed to use the ScopeLab console over the tailnet. "
                    "Allowed: the devices in SCOPELAB_CONSOLE_TAILNET_DEVICES (docker-compose.yml on the PC).", 403)(scope, receive, send)
        path = scope.get("path", "")
        if path.startswith("/api/"):
            if scope["method"] not in ("GET", "HEAD"):
                origin = headers.get("origin")
                if headers.get("x-scopelab") != "1" or (origin and origin not in ALLOWED_ORIGINS):
                    return await JSONResponse({"error": "cross-site request refused"}, 403)(scope, receive, send)
            if path not in OPEN_PATHS and not _session_ok(Request(scope)):
                return await JSONResponse({"error": "sign in first"}, 401)(scope, receive, send)
        await self.app(scope, receive, send)


def build_app() -> Starlette:
    routes = [
        Route("/api/auth/state", auth_state), Route("/api/auth/setup", auth_setup, methods=["POST"]),
        Route("/api/auth/login", auth_login, methods=["POST"]), Route("/api/auth/logout", auth_logout, methods=["POST"]),
        Route("/api/config", config), Route("/api/version", version), Route("/api/busy", busy),
        Route("/api/models/local", models_local), Route("/api/models/pull", models_pull, methods=["POST"]),
        Route("/api/models/delete", models_delete, methods=["POST"]), Route("/api/getting-started", getting_started),
        Route("/api/projects", projects_list), Route("/api/projects/active", projects_activate, methods=["POST"]),
        Route("/api/overview", overview),
        Route("/api/scope", scope_get), Route("/api/scope/add", scope_add, methods=["POST"]),
        Route("/api/scope/remove", scope_remove, methods=["POST"]),
        Route("/api/scope/requests", scope_requests), Route("/api/scope/requests/{rid}/decide", scope_request_decide, methods=["POST"]),
        Route("/api/scope/temp/add", scope_temp_add, methods=["POST"]), Route("/api/scope/temp/remove", scope_temp_remove, methods=["POST"]),
        Route("/api/vendor-secrets", vendor_secrets), Route("/api/vendor-secrets/set", vendor_secret_set, methods=["POST"]),
        Route("/api/vendor-secrets/delete", vendor_secret_delete, methods=["POST"]),
        Route("/api/files", files_list), Route("/api/files/upload", files_upload, methods=["POST"]),
        Route("/api/files/{fid:int}/content", file_content), Route("/api/files/{fid:int}/verify", file_verify, methods=["POST"]),
        Route("/api/files/{fid:int}/analyze", file_analyze, methods=["POST"]),
        Route("/api/files/{fid:int}/note", file_note, methods=["POST"]),
        Route("/api/findings", findings_list), Route("/api/findings/new", finding_create, methods=["POST"]),
        Route("/api/findings/{fid:int}", finding_get), Route("/api/findings/{fid:int}/update", finding_update, methods=["POST"]),
        Route("/api/notes", note_add, methods=["POST"]),
        Route("/api/assets", assets_list), Route("/api/assets/{aid:int}", asset_get),
        Route("/api/assets/{aid:int}/update", asset_update, methods=["POST"]),
        Route("/api/jobs", jobs_list), Route("/api/jobs/{jid}", job_get), Route("/api/jobs/{jid}/cancel", job_cancel, methods=["POST"]),
        Route("/api/timeline", timeline), Route("/api/audit/verify", audit_verify),
        Route("/api/handoffs", handoffs_list), Route("/api/handoffs/new", handoff_create, methods=["POST"]),
        Route("/api/handoffs/{hid:int}/answer", handoff_answer, methods=["POST"]),
        Route("/api/reports", reports_list), Route("/api/reports/new", report_create, methods=["POST"]),
        Route("/api/providers", chat.providers_list), Route("/api/providers/{pid}/key", chat.provider_key_set, methods=["POST"]),
        Route("/api/providers/{pid}/key/delete", chat.provider_key_delete, methods=["POST"]),
        Route("/api/models", chat.models_list),
        Route("/api/chats", chat.chats_list), Route("/api/chats/new", chat.chat_create, methods=["POST"]),
        Route("/api/chats/{cid}", chat.chat_get), Route("/api/chats/{cid}/settings", chat.chat_settings, methods=["POST"]),
        Route("/api/chats/{cid}/helpers", chat.chat_helpers),
        Route("/api/chats/{cid}/edit", chat.chat_edit, methods=["POST"]),
        Route("/api/chats/{cid}/send", chat.chat_send, methods=["POST"]), Route("/api/chats/{cid}/stop", chat.chat_stop, methods=["POST"]), Route("/api/chats/{cid}/compact", chat.chat_compact, methods=["POST"]), Route("/api/chats/{cid}/delete", chat.chat_delete, methods=["POST"]), Route("/api/chats/{cid}/retry", chat.chat_retry, methods=["POST"]),
        Route("/api/chats/{cid}/events", chat.chat_events),
        Route("/api/compare", chat.compare_create, methods=["POST"]), Route("/api/groups/{grp}/send", chat.group_send, methods=["POST"]),
    ]
    if STATIC_DIR.is_dir():
        routes.append(Mount("/", app=Static(directory=STATIC_DIR, html=True)))
    return Starlette(routes=routes)


app = Guard(build_app())


async def scan_loop() -> None:
    """Hash new tool output soon after a job finishes, so the record is close to the moment it was made."""
    while True:
        await asyncio.sleep(15)
        try:
            skip = await running_outputs()
            await asyncio.to_thread(_scan, skip)
        except Exception:
            pass
