"""ScopeLab console data: the findings store (shared with the MCP tools), files, events and the console login.

One SQLite file in the findings-data volume. Every write is timestamped (UTC) and attributed.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import threading

DB_PATH = pathlib.Path(os.environ.get("SCOPELAB_DB", "/data/findings.db"))
WORKSPACE = pathlib.Path(os.environ.get("SCOPELAB_WORKSPACE", "/workspace"))
SCOPE_DIR = pathlib.Path(os.environ.get("SCOPELAB_SCOPE_DIR", "/etc/seclab"))
SEVERITIES = ("info", "low", "medium", "high", "critical")
STATUSES = ("suspected", "confirmed", "false_positive", "fixed", "accepted")

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  name TEXT PRIMARY KEY COLLATE NOCASE, description TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS assets(
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, address TEXT NOT NULL COLLATE NOCASE, name TEXT, kind TEXT,
  tags TEXT, notes TEXT, created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(project, address));
CREATE TABLE IF NOT EXISTS services(
  id INTEGER PRIMARY KEY, asset_id INTEGER NOT NULL REFERENCES assets(id), port INTEGER NOT NULL,
  protocol TEXT NOT NULL DEFAULT 'tcp', state TEXT, name TEXT, product TEXT, version TEXT, notes TEXT,
  created TEXT NOT NULL, updated TEXT NOT NULL, UNIQUE(asset_id, port, protocol));
CREATE TABLE IF NOT EXISTS findings(
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, asset_id INTEGER REFERENCES assets(id),
  service_id INTEGER REFERENCES services(id), title TEXT NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL,
  description TEXT, evidence TEXT, cve TEXT, cvss REAL, recommendation TEXT, source TEXT,
  created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, asset_id INTEGER REFERENCES assets(id),
  finding_id INTEGER REFERENCES findings(id), text TEXT NOT NULL, source TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS handoffs(
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, chat TEXT, question TEXT NOT NULL, prompt_path TEXT,
  answer TEXT, answer_source TEXT, created TEXT NOT NULL, answered TEXT);
CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, client TEXT, project TEXT, tool TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, project TEXT NOT NULL, path TEXT NOT NULL UNIQUE, name TEXT NOT NULL, source TEXT NOT NULL,
  size INTEGER, sha256 TEXT, md5 TEXT, added TEXT NOT NULL, added_by TEXT, note TEXT,
  verified TEXT, verified_ok INTEGER);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, project TEXT, actor TEXT, kind TEXT NOT NULL, summary TEXT NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS auth(id INTEGER PRIMARY KEY CHECK (id = 1), pass_hash TEXT NOT NULL, salt TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, created TEXT NOT NULL, last_seen TEXT NOT NULL);
"""


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


_INIT_LOCK = threading.Lock()
_ready: set[str] = set()


def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if str(DB_PATH) not in _ready:
        # A brand-new database switches to WAL once, from one connection: several threads doing that at the same
        # moment (parallel tool calls on a fresh lab) could get "database is locked" despite the timeout.
        with _INIT_LOCK:
            if str(DB_PATH) not in _ready:
                first = sqlite3.connect(DB_PATH, timeout=15)
                try:
                    first.execute("PRAGMA journal_mode=WAL")
                    first.executescript(SCHEMA)
                finally:
                    first.close()
                _ready.add(str(DB_PATH))
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


def rows(cur) -> list[dict]:
    return [dict(r) for r in cur]


# --- projects ------------------------------------------------------------------------------------------


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.")[:80] or "default"


def project(con: sqlite3.Connection) -> str:
    row = con.execute("SELECT value FROM settings WHERE key='active_project'").fetchone()
    if row and row["value"]:
        return row["value"]
    t = now()
    con.execute("INSERT OR IGNORE INTO projects(name, description, created, updated) VALUES('default', 'Work not filed in a project', ?, ?)", (t, t))
    return "default"


def write_active_file(name: str) -> None:
    """Tell the Kali container which project new evidence belongs to (its scope folder is read-only there)."""
    try:
        tmp = SCOPE_DIR / ".active_project.tmp"
        tmp.write_text(slug(name) + "\n", encoding="utf-8")
        os.replace(tmp, SCOPE_DIR / "active_project")
    except OSError:
        pass


def set_project(con: sqlite3.Connection, name: str, description: str = "") -> tuple[str, bool]:
    name = re.sub(r"\s+", "-", name.strip())[:80]
    if not name:
        raise ValueError("Give a project name.")
    t = now()
    existed = con.execute("SELECT 1 FROM projects WHERE name=?", (name,)).fetchone() is not None
    con.execute("INSERT OR IGNORE INTO projects(name, description, created, updated) VALUES(?,?,?,?)", (name, description, t, t))
    if description:
        con.execute("UPDATE projects SET description=?, updated=? WHERE name=?", (description, t, name))
    con.execute("INSERT INTO settings(key, value) VALUES('active_project', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (name,))
    write_active_file(name)
    return name, existed


# --- shared helpers ------------------------------------------------------------------------------------


def norm_addr(address: str) -> str:
    return address.strip().lower().rstrip(".")


def find_asset(con: sqlite3.Connection, address: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM assets WHERE project=? AND address=?", (project(con), norm_addr(address))).fetchone()


def get_or_create_asset(con: sqlite3.Connection, address: str) -> int:
    # Insert-if-missing, then read: models call tools in parallel, and two calls recording the same new device at
    # once used to collide on UNIQUE(project, address).
    p, a, t = project(con), norm_addr(address), now()
    con.execute("INSERT OR IGNORE INTO assets(project, address, created, updated) VALUES(?,?,?,?)", (p, a, t, t))
    return con.execute("SELECT id FROM assets WHERE project=? AND address=?", (p, a)).fetchone()["id"]


def service_id(con: sqlite3.Connection, asset_id: int, port: int, protocol: str) -> int | None:
    row = con.execute("SELECT id FROM services WHERE asset_id=? AND port=? AND protocol=?",
                      (asset_id, port, protocol.lower())).fetchone()
    return row["id"] if row else None


def fmt_finding(r) -> str:
    where = r["address"] or "general"
    if r["port"]:
        where += f":{r['port']}/{r['protocol']}"
    extra = " ".join(x for x in (r["cve"] or "", f"CVSS {r['cvss']}" if r["cvss"] is not None else "") if x)
    return f"#{r['id']} [{r['severity']}/{r['status']}] {r['title']} ({where}){' ' + extra if extra else ''}"


FINDING_SELECT = """
SELECT f.*, a.address, s.port, s.protocol FROM findings f
LEFT JOIN assets a ON a.id=f.asset_id LEFT JOIN services s ON s.id=f.service_id
"""
SEVERITY_ORDER = (" CASE f.severity WHEN 'critical' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2"
                  " WHEN 'low' THEN 3 ELSE 4 END")


def log_change(con: sqlite3.Connection, client: str, tool: str, detail: str) -> None:
    con.execute("INSERT INTO changes(ts, client, project, tool, detail) VALUES(?,?,?,?,?)",
                (now(), client, project(con), tool, detail[:2000]))


def event(con: sqlite3.Connection, actor: str, kind: str, summary: str, detail: dict | None = None,
          proj: str | None = None) -> None:
    con.execute("INSERT INTO events(ts, project, actor, kind, summary, detail) VALUES(?,?,?,?,?,?)",
                (now(), proj if proj is not None else project(con), actor, kind, summary[:500],
                 json.dumps(detail, ensure_ascii=False) if detail else None))


# --- files (chain of custody) --------------------------------------------------------------------------


def hash_file(path: pathlib.Path) -> tuple[int, str, str]:
    sha, md5, size = hashlib.sha256(), hashlib.md5(), 0
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            sha.update(chunk)
            md5.update(chunk)
            size += len(chunk)
    return size, sha.hexdigest(), md5.hexdigest()


def register_file(con: sqlite3.Connection, path: pathlib.Path, source: str, added_by: str, proj: str,
                  note: str = "") -> int:
    rel = str(path.relative_to(WORKSPACE))
    row = con.execute("SELECT id FROM files WHERE path=?", (rel,)).fetchone()
    if row:
        return row["id"]
    size, sha, md5 = hash_file(path)
    t = now()
    fid = con.execute("INSERT INTO files(project, path, name, source, size, sha256, md5, added, added_by, note, verified, verified_ok)"
                      " VALUES(?,?,?,?,?,?,?,?,?,?,?,1)",
                      (proj, rel, path.name, source, size, sha, md5, t, added_by, note, t)).lastrowid
    return fid


def scan_workspace(con: sqlite3.Connection, skip: set[str] | None = None, min_age: float = 20.0) -> int:
    """Register files that tools, reports and hand-offs wrote since the last look, with their hashes.
    Files still being written (a running job's output, or changed in the last min_age seconds) wait for the
    next look, so the recorded hash is the finished file's."""
    import time as _time

    skip = skip or set()
    added = 0
    known = {r["path"] for r in con.execute("SELECT path FROM files")}
    projects = {slug(r["name"]): r["name"] for r in con.execute("SELECT name FROM projects")}
    for folder, source in (("evidence", "tool"), ("reports", "report"), ("handoff", "handoff"), ("samples", "sample")):
        base = WORKSPACE / folder
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file() or p.name.startswith("."):
                continue
            rel = str(p.relative_to(WORKSPACE))
            if rel in known or any(str(p).startswith(s) for s in skip):
                continue
            try:
                if _time.time() - p.stat().st_mtime < min_age:
                    continue
            except OSError:
                continue
            parts = p.relative_to(base).parts
            proj = projects.get(parts[0], "default") if len(parts) > 1 else project(con)
            try:
                register_file(con, p, source, "workspace scan", proj)
                added += 1
            except OSError:
                continue
    return added
