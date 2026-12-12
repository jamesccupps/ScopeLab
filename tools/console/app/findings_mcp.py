"""The findings store's MCP tools (scopelab-findings), used by LibreChat and Claude Code.

Work is grouped in projects (a device, a network, an app or a firmware image). The active project is shared
by every chat, Claude Code and the console, so any chat can carry on where another stopped.
"""

from __future__ import annotations

import contextvars
import datetime
import pathlib
import re
import sqlite3
import xml.etree.ElementTree as ET

from mcp.server.mcpserver import Context, MCPServer

from store import (FINDING_SELECT, SEVERITIES, SEVERITY_ORDER, STATUSES, WORKSPACE, db, find_asset, fmt_finding,
                   get_or_create_asset, norm_addr, now, project, register_file, service_id, set_project)
import store
from scope import host_path as scope_host_path

mcp = MCPServer(
    name="scopelab-findings",
    version="0.2.0",
    instructions=(
        "The ScopeLab findings store, shared by every chat and by Claude Code. Work is grouped in projects; "
        "start by calling project_current (or project_set when the user starts or switches work). Look things "
        "up before re-scanning (get_asset, list_findings, search). Record what you learn as you go: assets, "
        "open services, findings with severity and evidence (paths under /workspace/evidence or short "
        "excerpts), notes for leads and decisions. Mark wrong findings false_positive. For a question to a "
        "chat that is not connected (e.g. Gemini in the browser), use handoff_prompt, then record_answer."
    ),
)


# Who is calling: set by the HTTP layer for MCP clients, or by the console for actions you take in it.
CLIENT: contextvars.ContextVar[str] = contextvars.ContextVar("scopelab_client", default="?")


def who(ctx: Context | None) -> str:
    try:
        return ctx.request_context.request.scope.get("scopelab_client", "?")
    except Exception:
        return CLIENT.get()


def log_change(con: sqlite3.Connection, ctx: Context | None, tool: str, detail: str) -> None:
    store.log_change(con, who(ctx), tool, detail)


# --- projects ----------------------------------------------------------------------------------------


@mcp.tool(structured_output=False)
def project_set(ctx: Context, name: str, description: str = "") -> str:
    """Switch every chat to a project, creating it if new (e.g. "office-hvac-controller", "home-router",
    "camera-firmware"). Everything recorded afterwards goes into it. Call when the user starts or switches work."""
    with db() as con:
        try:
            name, existed = set_project(con, name, description)
        except ValueError as e:
            return str(e)
        log_change(con, ctx, "project_set", name)
        store.event(con, who(ctx), "project", f"Switched to project {name}", proj=name)
        # The chat that asked for the switch moves with it (and its helpers' sub-chats), so it stays in the list
        # of the project it's working on.
        moved = 0
        m = re.match(r"chat ([0-9a-f]{8})\b", who(ctx) or "")
        if m:
            try:
                moved = con.execute("UPDATE chats SET project=? WHERE id LIKE ? OR parent LIKE ?",
                                    (name, m.group(1) + "%", m.group(1) + "%")).rowcount
            except sqlite3.Error:
                moved = 0
    return (f"Active project: {name} ({'existing' if existed else 'new'}). Every chat now records here"
            + (" (this chat moved there too)" if moved else "") + ".\n\n" + summary())


@mcp.tool(structured_output=False)
def project_current() -> str:
    """The active project, its description and what is recorded in it."""
    with db() as con:
        name = project(con)
        row = con.execute("SELECT description FROM projects WHERE name=?", (name,)).fetchone()
    desc = f": {row['description']}" if row and row["description"] else ""
    return f"Active project: {name}{desc}\n" + summary()


@mcp.tool(structured_output=False)
def project_list() -> str:
    """All projects with their asset and open-finding counts."""
    with db() as con:
        active = project(con)
        rows = con.execute(
            "SELECT p.name, p.description, p.updated,"
            " (SELECT COUNT(*) FROM assets a WHERE a.project=p.name) n_assets,"
            " (SELECT COUNT(*) FROM findings f WHERE f.project=p.name AND f.status NOT IN ('false_positive','fixed')) n_open"
            " FROM projects p ORDER BY p.updated DESC").fetchall()
    return "\n".join(f"{'* ' if r['name'] == active else '  '}{r['name']}: {r['n_assets']} assets, {r['n_open']} open findings"
                     f"{' (' + r['description'] + ')' if r['description'] else ''}" for r in rows) or "No projects."


# --- recording ---------------------------------------------------------------------------------------


@mcp.tool(structured_output=False)
def record_asset(ctx: Context, address: str, name: str = "", kind: str = "", tags: str = "", notes: str = "") -> str:
    """Add or update an asset in the active project: an IP, host name, URL, device or file. kind e.g. host,
    web app, router, PLC, IoT device, firmware image, binary. Empty fields leave the stored value unchanged."""
    with db() as con:
        aid = get_or_create_asset(con, address)
        for col, val in (("name", name), ("kind", kind), ("tags", tags), ("notes", notes)):
            if val:
                con.execute(f"UPDATE assets SET {col}=?, updated=? WHERE id=?", (val, now(), aid))
        log_change(con, ctx, "record_asset", address)
        p = project(con)
    return f"Asset {norm_addr(address)} saved in {p}."


@mcp.tool(structured_output=False)
def record_service(ctx: Context, address: str, port: int, protocol: str = "tcp", state: str = "open",
                   name: str = "", product: str = "", version: str = "", notes: str = "") -> str:
    """Add or update a service on an asset (creates the asset if needed)."""
    with db() as con:
        aid = get_or_create_asset(con, address)
        t = now()
        # Insert-if-missing, then set what was given (parallel calls for the same service don't collide).
        con.execute("INSERT OR IGNORE INTO services(asset_id, port, protocol, state, created, updated) VALUES(?,?,?,?,?,?)",
                    (aid, port, protocol.lower(), state or "open", t, t))
        sid = service_id(con, aid, port, protocol)
        for col, val in (("state", state), ("name", name), ("product", product), ("version", version), ("notes", notes)):
            if val:
                con.execute(f"UPDATE services SET {col}=?, updated=? WHERE id=?", (val, t, sid))
        log_change(con, ctx, "record_service", f"{address}:{port}/{protocol}")
    return f"Service {norm_addr(address)}:{port}/{protocol.lower()} saved."


@mcp.tool(structured_output=False)
def record_finding(ctx: Context, title: str, severity: str, description: str, address: str = "", port: int = 0,
                   protocol: str = "tcp", status: str = "suspected", evidence: str = "", cve: str = "",
                   cvss: float | None = None, recommendation: str = "", source: str = "") -> str:
    """Record a finding in the active project. severity: info, low, medium, high, critical. status:
    suspected (default until verified), confirmed, false_positive, fixed, accepted. evidence: file paths
    under /workspace/evidence and/or short excerpts. source: which model or tool found it."""
    severity, status = severity.lower().strip(), status.lower().strip()
    if severity not in SEVERITIES:
        return f"severity must be one of {', '.join(SEVERITIES)}"
    if status not in STATUSES:
        return f"status must be one of {', '.join(STATUSES)}"
    with db() as con:
        aid = get_or_create_asset(con, address) if address else None
        sid = None
        t = now()
        if aid and port:
            con.execute("INSERT OR IGNORE INTO services(asset_id, port, protocol, state, created, updated) VALUES(?,?,?,?,?,?)",
                        (aid, port, protocol.lower(), "open", t, t))  # insert-if-missing: parallel calls don't collide
            sid = service_id(con, aid, port, protocol)
        fid = con.execute(
            "INSERT INTO findings(project, asset_id, service_id, title, severity, status, description, evidence, cve,"
            " cvss, recommendation, source, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (project(con), aid, sid, title, severity, status, description, evidence, cve, cvss, recommendation,
             source or who(ctx), t, t)).lastrowid
        log_change(con, ctx, "record_finding", f"#{fid} {title}")
    return f"Finding #{fid} saved ({severity}, {status})."


@mcp.tool(structured_output=False)
def update_finding(ctx: Context, finding_id: int, status: str = "", severity: str = "", description: str = "",
                   add_evidence: str = "", recommendation: str = "", cve: str = "", cvss: float | None = None) -> str:
    """Change a finding: e.g. mark it confirmed or false_positive, raise or lower severity, add evidence."""
    with db() as con:
        row = con.execute("SELECT * FROM findings WHERE id=?", (finding_id,)).fetchone()
        if not row:
            return f"No finding #{finding_id}."
        changes: dict = {}
        if status:
            if status.lower() not in STATUSES:
                return f"status must be one of {', '.join(STATUSES)}"
            changes["status"] = status.lower()
        if severity:
            if severity.lower() not in SEVERITIES:
                return f"severity must be one of {', '.join(SEVERITIES)}"
            changes["severity"] = severity.lower()
        for col, val in (("description", description), ("recommendation", recommendation), ("cve", cve)):
            if val:
                changes[col] = val
        if cvss is not None:
            changes["cvss"] = cvss
        if add_evidence:
            changes["evidence"] = ((row["evidence"] or "") + "\n" + add_evidence).strip()
        if not changes:
            return "Nothing to change."
        for col, val in changes.items():
            con.execute(f"UPDATE findings SET {col}=?, updated=? WHERE id=?", (val, now(), finding_id))
        log_change(con, ctx, "update_finding", f"#{finding_id} {', '.join(changes)}")
    return f"Finding #{finding_id} updated ({', '.join(changes)})."


@mcp.tool(structured_output=False)
def add_note(ctx: Context, text: str, address: str = "", finding_id: int = 0, source: str = "") -> str:
    """A free-form note in the active project: an observation, a lead to follow, a decision, a summary of
    where a chat left off. Optionally tied to an asset or finding."""
    with db() as con:
        aid = get_or_create_asset(con, address) if address else None
        nid = con.execute("INSERT INTO notes(project, asset_id, finding_id, text, source, created) VALUES(?,?,?,?,?,?)",
                          (project(con), aid, finding_id or None, text, source or who(ctx), now())).lastrowid
        log_change(con, ctx, "add_note", text[:200])
    return f"Note {nid} saved."


@mcp.tool(structured_output=False)
def scope_request(ctx: Context, value: str, kind: str, reason: str, minutes: int = 60, device: str = "") -> str:
    """Ask the user to allow something for a while; they see an Approve/Deny card in the console and the allowance
    ends by itself. kind 'target': a device or host to test (only one the user owns or may test). kind 'name': a
    host name or address that only appears in commands as text and is never contacted, e.g. a vendor's cloud
    server written back into a device's settings while cleaning up, or an NTP/DNS server value. kind 'relay':
    value 'host:port' of the server an in-scope device talks to (its cloud), with device = that device's IP: the
    LAN worker's relay_start may then carry that device's own connections there while saving what passes (only
    the relay can reach that server). kind 'client': value = a vendor's host name (its app API, e.g.
    wap.tplinkcloud.com) for using the user's own account there with scopelab-web vendor_request (plain HTTPS
    requests; secrets are filled in by the console). Never ask for someone else's servers as a target. The LAN
    worker's own addresses need no request. minutes: 5 to 480."""
    import scope_edit
    try:
        with db() as con:
            r = scope_edit.request_add(con, value, kind, minutes, reason, who(ctx), project(con), device)
            if not r["duplicate"]:
                store.event(con, who(ctx), "scope", f"Asked to allow {value}{' for ' + device if device else ''} ({scope_edit.TEMP_KINDS[kind]}, "
                            f"{max(5, min(int(minutes or 60), 480))} min): {reason[:200]}", {"request": r["id"]})
    except ValueError as e:
        return f"Not asked: {e}"
    if r["duplicate"]:
        return f"That's already waiting for the user (request {r['id']}). Tell them it's on the console's Approve card."
    return (f"Asked the user (request {r['id']}): they'll see an Approve/Deny card in the console. Tell them what you "
            "asked for and why, then wait: scope_show lists it once they approve it.")


def _workspace_path(path: str) -> pathlib.Path | None:
    p = pathlib.Path(path)
    p = (p if p.is_absolute() else WORKSPACE / p).resolve()
    try:
        p.relative_to(WORKSPACE.resolve())
    except ValueError:
        return None
    if not p.exists() and p.name:
        # A LAN worker reports its own path (/workspace/evidence/<project>/<file>); on the PC the console copies it to
        # evidence/<project>/worker-<name>/<file>, about 20-30 s after the tool finishes.
        hits = sorted(WORKSPACE.glob(f"evidence/*/worker-*/{p.name}"))
        if hits:
            return hits[-1]
    return p


def _not_here_yet(path: str) -> str:
    return (f"{path} isn't on the PC yet. If a LAN worker tool (kali-lan) made it, the console copies it over about "
            "20-30 seconds after the tool finishes, into evidence/<project>/worker-lan/: try again in half a minute.")


@mcp.tool(structured_output=False)
def import_nmap(ctx: Context, path: str) -> str:
    """Import an nmap XML file (the .xml the nmap_scan tool saves under /workspace/evidence) into the active
    project: hosts that are up become assets, their open ports become services with product and version."""
    p = _workspace_path(path)
    if p is None:
        return f"{path} is not a file under /workspace."
    if not p.is_file():
        return _not_here_yet(path) if "/evidence/" in str(path) else f"{path} is not a file under /workspace."
    if p.stat().st_size > 50_000_000:
        return "File is larger than 50 MB; split the scan."
    try:
        root = ET.parse(p).getroot()
    except ET.ParseError as e:
        return f"Not valid nmap XML (the scan may still be running): {e}"
    hosts = services = 0
    with db() as con:
        for h in root.iter("host"):
            st = h.find("status")
            if st is not None and st.get("state") != "up":
                continue
            addrs = [a.get("addr") for a in h.findall("address") if a.get("addrtype") in ("ipv4", "ipv6")]
            if not addrs:
                continue
            aid = get_or_create_asset(con, addrs[0])
            hosts += 1
            names = [n.get("name") for n in h.findall("hostnames/hostname") if n.get("name")]
            macs = [a for a in h.findall("address") if a.get("addrtype") == "mac"]
            if names:
                con.execute("UPDATE assets SET name=COALESCE(NULLIF(name,''), ?), updated=? WHERE id=?", (names[0], now(), aid))
            if macs:
                vendor = macs[0].get("vendor") or ""
                note = f"MAC {macs[0].get('addr')}" + (f" ({vendor})" if vendor else "")
                con.execute("UPDATE assets SET notes=COALESCE(NULLIF(notes,''), ?), updated=? WHERE id=?", (note, now(), aid))
            for port in h.findall("ports/port"):
                state = port.find("state")
                if state is None or state.get("state") not in ("open", "open|filtered"):
                    continue
                svc = port.find("service")
                attrs = svc.attrib if svc is not None else {}
                version = " ".join(x for x in (attrs.get("version", ""), attrs.get("extrainfo", "")) if x)
                num, proto, t = int(port.get("portid")), port.get("protocol", "tcp"), now()
                sid = service_id(con, aid, num, proto)
                if sid is None:
                    con.execute(
                        "INSERT INTO services(asset_id, port, protocol, state, name, product, version, created, updated)"
                        " VALUES(?,?,?,?,?,?,?,?,?)",
                        (aid, num, proto, state.get("state"), attrs.get("name", ""), attrs.get("product", ""), version, t, t))
                else:
                    con.execute("UPDATE services SET state=?, name=COALESCE(NULLIF(?,''),name), "
                                "product=COALESCE(NULLIF(?,''),product), version=COALESCE(NULLIF(?,''),version), updated=? WHERE id=?",
                                (state.get("state"), attrs.get("name", ""), attrs.get("product", ""), version, t, sid))
                services += 1
        log_change(con, ctx, "import_nmap", f"{p}: {hosts} hosts, {services} services")
        proj = project(con)
    return f"Imported {hosts} hosts and {services} open services from {p.name} into {proj}."


# --- looking things up -------------------------------------------------------------------------------


@mcp.tool(structured_output=False)
def get_asset(address: str) -> str:
    """Everything known about one asset in the active project: details, services, findings and notes."""
    with db() as con:
        a = find_asset(con, address)
        if not a:
            return f"Nothing recorded for {address} in project {project(con)}."
        out = [f"{a['address']}" + (f" ({a['name']})" if a["name"] else "") + (f", {a['kind']}" if a["kind"] else "")]
        for col in ("tags", "notes"):
            if a[col]:
                out.append(f"{col}: {a[col]}")
        svcs = con.execute("SELECT * FROM services WHERE asset_id=? ORDER BY protocol, port", (a["id"],)).fetchall()
        if svcs:
            out.append("Services:")
            out += [f"  {s['port']}/{s['protocol']} {s['state'] or ''} {s['name'] or ''} {s['product'] or ''} {s['version'] or ''}".rstrip()
                    for s in svcs]
        fs = con.execute(FINDING_SELECT + " WHERE f.asset_id=? ORDER BY f.id", (a["id"],)).fetchall()
        if fs:
            out.append("Findings:")
            out += ["  " + fmt_finding(f) for f in fs]
        ns = con.execute("SELECT * FROM notes WHERE asset_id=? ORDER BY id", (a["id"],)).fetchall()
        if ns:
            out.append("Notes:")
            out += [f"  {n['created'][:10]} {n['source'] or ''}: {n['text']}" for n in ns]
    return "\n".join(out)


@mcp.tool(structured_output=False)
def list_assets(query: str = "") -> str:
    """Assets in the active project (or those whose address, name, kind, tags or notes contain query)."""
    like = f"%{query}%"
    with db() as con:
        rows = con.execute(
            "SELECT a.*, (SELECT COUNT(*) FROM services s WHERE s.asset_id=a.id) AS n_svc,"
            " (SELECT COUNT(*) FROM findings f WHERE f.asset_id=a.id AND f.status NOT IN ('false_positive','fixed')) AS n_find"
            " FROM assets a WHERE a.project=? AND (?='' OR a.address LIKE ? OR a.name LIKE ? OR a.kind LIKE ? OR a.tags LIKE ?"
            " OR a.notes LIKE ?) ORDER BY a.address", (project(con), query, like, like, like, like, like)).fetchall()
    if not rows:
        return "No assets recorded in this project." if not query else f"No assets match {query!r}."
    return "\n".join(f"{r['address']}{' (' + r['name'] + ')' if r['name'] else ''}{', ' + r['kind'] if r['kind'] else ''}"
                     f": {r['n_svc']} services, {r['n_find']} open findings" for r in rows)


@mcp.tool(structured_output=False)
def list_findings(severity: str = "", status: str = "", address: str = "", query: str = "") -> str:
    """Findings in the active project, filtered by severity, status, asset address or text, most severe first."""
    with db() as con:
        sql = FINDING_SELECT + " WHERE f.project=?"
        params: list = [project(con)]
        if severity:
            sql += " AND f.severity=?"
            params.append(severity.lower())
        if status:
            sql += " AND f.status=?"
            params.append(status.lower())
        if address:
            sql += " AND a.address=?"
            params.append(norm_addr(address))
        if query:
            sql += " AND (f.title LIKE ? OR f.description LIKE ? OR f.cve LIKE ? OR f.evidence LIKE ?)"
            params += [f"%{query}%"] * 4
        rows = con.execute(sql + " ORDER BY" + SEVERITY_ORDER + ", f.id", params).fetchall()
    return "\n".join(fmt_finding(r) for r in rows) if rows else "No findings match."


@mcp.tool(structured_output=False)
def get_finding(finding_id: int) -> str:
    """One finding in full, with its notes."""
    with db() as con:
        r = con.execute(FINDING_SELECT + " WHERE f.id=?", (finding_id,)).fetchone()
        if not r:
            return f"No finding #{finding_id}."
        out = [fmt_finding(r), f"project: {r['project']}"]
        for col in ("description", "evidence", "recommendation", "source", "created", "updated"):
            if r[col]:
                out.append(f"{col}: {r[col]}")
        for n in con.execute("SELECT * FROM notes WHERE finding_id=? ORDER BY id", (finding_id,)).fetchall():
            out.append(f"note {n['created'][:10]} {n['source'] or ''}: {n['text']}")
    return "\n".join(out)


@mcp.tool(structured_output=False)
def search(query: str, all_projects: bool = False) -> str:
    """Search assets, services, findings and notes for text (product names, CVEs, versions, words) in the
    active project, or in every project."""
    like = f"%{query}%"
    out = []
    with db() as con:
        p = project(con)
        pf = "1=1" if all_projects else "a.project=?"
        pp: tuple = () if all_projects else (p,)
        for r in con.execute(f"SELECT a.project, a.address, a.name FROM assets a WHERE {pf} AND (a.address LIKE ? OR a.name LIKE ?"
                             " OR a.notes LIKE ? OR a.tags LIKE ?)", pp + (like,) * 4):
            out.append(f"[{r['project']}] asset {r['address']}{' (' + r['name'] + ')' if r['name'] else ''}")
        for r in con.execute(f"SELECT a.project, a.address, s.* FROM services s JOIN assets a ON a.id=s.asset_id WHERE {pf} AND"
                             " (s.name LIKE ? OR s.product LIKE ? OR s.version LIKE ? OR s.notes LIKE ?)", pp + (like,) * 4):
            out.append(f"[{r['project']}] service {r['address']}:{r['port']}/{r['protocol']} "
                       f"{r['product'] or r['name'] or ''} {r['version'] or ''}".rstrip())
        ff = "1=1" if all_projects else "f.project=?"
        for r in con.execute(FINDING_SELECT + f" WHERE {ff} AND (f.title LIKE ? OR f.description LIKE ? OR f.cve LIKE ?"
                             " OR f.evidence LIKE ?)", pp + (like,) * 4):
            out.append(f"[{r['project']}] finding " + fmt_finding(r))
        nf = "1=1" if all_projects else "project=?"
        for r in con.execute(f"SELECT * FROM notes WHERE {nf} AND text LIKE ?", pp + (like,)):
            out.append(f"[{r['project']}] note {r['id']}: {r['text'][:200]}")
    return "\n".join(out) if out else f"Nothing matches {query!r}."


@mcp.tool(structured_output=False)
def summary() -> str:
    """The active project in numbers: assets, services, findings by severity and status, open hand-offs,
    and the latest notes (where earlier chats left off)."""
    with db() as con:
        p = project(con)
        a = con.execute("SELECT COUNT(*) FROM assets WHERE project=?", (p,)).fetchone()[0]
        s = con.execute("SELECT COUNT(*) FROM services s JOIN assets a ON a.id=s.asset_id WHERE a.project=?", (p,)).fetchone()[0]
        by_sev = con.execute("SELECT severity, COUNT(*) n FROM findings WHERE project=? AND status NOT IN ('false_positive','fixed')"
                             " GROUP BY severity", (p,)).fetchall()
        by_status = con.execute("SELECT status, COUNT(*) n FROM findings WHERE project=? GROUP BY status", (p,)).fetchall()
        h = con.execute("SELECT COUNT(*) FROM handoffs WHERE project=? AND answer IS NULL", (p,)).fetchone()[0]
        notes = con.execute("SELECT created, source, text FROM notes WHERE project=? ORDER BY id DESC LIMIT 3", (p,)).fetchall()
    sev = ", ".join(f"{r['severity']} {r['n']}" for r in by_sev) or "none"
    st = ", ".join(f"{r['status']} {r['n']}" for r in by_status) or "none"
    out = f"Project {p}: {a} assets, {s} services. Open findings by severity: {sev}. By status: {st}. Unanswered hand-offs: {h}."
    if notes:
        out += "\nLatest notes:\n" + "\n".join(f"  {n['created'][:16]} {n['source'] or ''}: {n['text'][:300]}" for n in notes)
    return out


@mcp.tool(structured_output=False)
def export_report(ctx: Context, name: str = "") -> str:
    """Write a Markdown report of the active project (assets, services, findings) to /workspace/reports."""
    with db() as con:
        p = project(con)
        title = name or p
        fname = re.sub(r"[^a-zA-Z0-9_-]+", "-", title).strip("-")[:60] or "report"
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        path = WORKSPACE / "reports" / store.slug(p) / f"{fname}-{stamp}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [f"# ScopeLab report: {title}", f"Project {p}, generated {now()}", "", "## Summary", summary(), "", "## Findings"]
        fs = con.execute(FINDING_SELECT + " WHERE f.project=? AND f.status != 'false_positive' ORDER BY" + SEVERITY_ORDER + ", f.id",
                         (p,)).fetchall()
        for f in fs:
            lines += ["", f"### {fmt_finding(f)}"]
            for col in ("description", "evidence", "recommendation", "source"):
                if f[col]:
                    lines.append(f"**{col.capitalize()}:** {f[col]}")
        lines += ["", "## Assets"]
        for a in con.execute("SELECT address FROM assets WHERE project=? ORDER BY address", (p,)).fetchall():
            lines += ["", "```", get_asset(a["address"]), "```"]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        register_file(con, path, "report", who(ctx), p)
        log_change(con, ctx, "export_report", str(path))
    return f"Report written to {scope_host_path('workspace', 'reports', store.slug(p), path.name)}."


# --- hand-offs to chats that are not connected -------------------------------------------------------


@mcp.tool(structured_output=False)
def handoff_prompt(ctx: Context, question: str, chat: str = "Gemini", addresses: list[str] | None = None,
                   finding_ids: list[int] | None = None, background: str = "") -> str:
    """Write a self-contained prompt for a chat that is not connected here (e.g. Gemini or ChatGPT in the
    browser): the question, the relevant assets and findings, and how to answer. The user pastes it there
    and brings the answer back with record_answer. Returns the prompt and saves it under /workspace/handoff."""
    parts = [
        "I'm doing security research in my own lab: the systems involved are mine or ones I have permission "
        "to test. I'd like your input on the question below.",
        "",
        "## Question",
        question.strip(),
    ]
    if background.strip():
        parts += ["", "## Background", background.strip()]
    for addr in addresses or []:
        parts += ["", f"## What's known about {addr}", get_asset(addr)]
    for fid in finding_ids or []:
        parts += ["", f"## Finding #{fid}", get_finding(fid)]
    parts += [
        "",
        "## How to answer",
        "- Cite sources (links) for facts, versions and CVEs; say when you're unsure or inferring.",
        "- Keep it specific to the details above; note anything you'd want verified on the system itself.",
        "- End with a short list of concrete next steps.",
    ]
    prompt = "\n".join(parts) + "\n"
    with db() as con:
        hid = con.execute("INSERT INTO handoffs(project, chat, question, created) VALUES(?,?,?,?)",
                          (project(con), chat, question, now())).lastrowid
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
        p = project(con)
        path = WORKSPACE / "handoff" / store.slug(p) / f"{stamp}-{hid}-{re.sub(r'[^a-zA-Z0-9]+', '-', chat).lower()}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(prompt, encoding="utf-8")
        register_file(con, path, "handoff", who(ctx), p)
        con.execute("UPDATE handoffs SET prompt_path=? WHERE id=?", (str(path), hid))
        log_change(con, ctx, "handoff_prompt", f"#{hid} for {chat}: {question[:150]}")
    return (f"Hand-off #{hid} for {chat}, saved to {scope_host_path('workspace', 'handoff', store.slug(p), path.name)}. "
            f"Paste the text below into {chat}, then give its answer to record_answer({hid}, ...).\n\n---\n{prompt}")


@mcp.tool(structured_output=False)
def record_answer(ctx: Context, handoff_id: int, answer: str, source: str = "") -> str:
    """Store the answer another chat gave to a hand-off prompt, so every chat can use it."""
    with db() as con:
        row = con.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
        if not row:
            return f"No hand-off #{handoff_id}."
        con.execute("UPDATE handoffs SET answer=?, answer_source=?, answered=? WHERE id=?",
                    (answer, source or row["chat"], now(), handoff_id))
        con.execute("INSERT INTO notes(project, text, source, created) VALUES(?,?,?,?)",
                    (row["project"], f"Answer to hand-off #{handoff_id} ({row['question'][:120]}): {answer}",
                     source or row["chat"], now()))
        log_change(con, ctx, "record_answer", f"#{handoff_id}")
    return f"Answer to hand-off #{handoff_id} saved (also searchable as a note)."


@mcp.tool(structured_output=False)
def list_handoffs(unanswered_only: bool = False) -> str:
    """Hand-off prompts in the active project and whether they have an answer."""
    with db() as con:
        rows = con.execute("SELECT * FROM handoffs WHERE project=?" + (" AND answer IS NULL" if unanswered_only else "") +
                           " ORDER BY id DESC LIMIT 50", (project(con),)).fetchall()
    if not rows:
        return "No hand-offs."
    return "\n".join(f"#{r['id']} {r['created'][:16]} {r['chat']}: {r['question'][:100]}"
                     f" ({'answered' if r['answer'] else 'waiting'})" for r in rows)
