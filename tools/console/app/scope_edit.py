"""Reading and writing the scope file from the console. Only the console (you, signed in) writes it; the Kali
container mounts it read-only, and no model has a way to reach this code."""

from __future__ import annotations

import datetime
import os
import pathlib
import tempfile

import yaml

import scope as scopelib
from store import SCOPE_DIR, now

SCOPE_FILE = SCOPE_DIR / "scope.yaml"
# The worker's neighbour table, which the console copies here: devices in scope by MAC are known by address.
scopelib.NEIGH_FILE = str(SCOPE_DIR / "neighbors.json")

HEADER = """\
# ScopeLab scope: the ONLY targets the Kali tools may touch.
#
# Edit it in the ScopeLab console (Targets), or here by hand. Add only systems you own or have written
# permission to test. Nothing else can be scanned: the tool server refuses it, and the Kali container's
# firewall blocks it. Changes apply within about 5 seconds.
#
# Each entry: an IP address, a network (CIDR), a host name or a URL (its host is used), or a device's MAC
# address (in quotes; used by the LAN worker: the device wherever it is). An IP with 'mac:' is pinned: allowed
# only while that device has the address. Wildcards are not supported. 'note' records the authorization;
# 'until' (YYYY-MM-DD) ends it automatically.
"""


def _raw() -> dict:
    try:
        data = yaml.safe_load(SCOPE_FILE.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        data = {}
    if not isinstance(data, dict):
        raise ValueError("The scope file is not in the expected format; fix it by hand first.")
    data.setdefault("targets", [])
    data.setdefault("exclude", [])
    for key in ("targets", "exclude"):
        if data[key] is None:
            data[key] = []
        if not isinstance(data[key], list):
            raise ValueError(f"'{key}' in the scope file is not a list; fix it by hand first.")
    return data


def _entry_value(raw) -> str:
    if isinstance(raw, dict):
        return str(raw.get("target") or raw.get("host") or "").strip()
    return str(raw or "").strip()


def _write(data: dict) -> None:
    body = yaml.safe_dump({"targets": data["targets"], "exclude": data["exclude"]}, sort_keys=False,
                          allow_unicode=True, default_flow_style=False)
    SCOPE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=SCOPE_DIR, prefix=".scope-", suffix=".yaml")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        f.write(HEADER + "\n" + body)
    os.chmod(tmp, 0o644)
    os.replace(tmp, SCOPE_FILE)


def describe() -> dict:
    """Every entry with its state: active, expired or a problem, and what a host name resolves to now."""
    data = _raw()
    today = datetime.date.today()
    out: dict = {"targets": [], "exclude": [], "file": scopelib.SCOPE_FILE_ON_PC}
    for key in ("targets", "exclude"):
        for raw in data[key]:
            value = _entry_value(raw)
            info = raw if isinstance(raw, dict) else {}
            item = {"target": value, "note": str(info.get("note") or ""), "until": str(info.get("until") or ""),
                    "added": str(info.get("added") or ""), "added_by": str(info.get("added_by") or ""),
                    "state": "active", "problem": "", "resolves_to": [], "kind": "address",
                    "mac": scopelib.norm_mac(info.get("mac")) or ""}
            host = scopelib.host_of(value)
            if scopelib.norm_mac(value):
                item["kind"] = "mac"
            elif info.get("mac") is not None:
                item["kind"] = "pinned"
                if not item["mac"]:
                    item.update(state="problem", problem="'mac' is not a MAC address")
            elif value.startswith("*."):
                item.update(state="problem", problem="wildcards are not supported")
            elif scopelib._as_network(host) is None and not scopelib._valid_hostname(host):
                item.update(state="problem", problem="not an IP address, network or host name")
            elif scopelib._as_network(host) is None:
                item["resolves_to"] = scopelib.resolve(host)
                if not item["resolves_to"]:
                    item["problem"] = "does not resolve right now"
            if item["until"]:
                try:
                    if datetime.date.fromisoformat(item["until"]) < today:
                        item["state"] = "expired"
                except ValueError:
                    item.update(state="problem", problem="'until' is not a date")
            out[key].append(item)
    return out


def add(target: str, note: str, until: str, exclude: bool, actor: str, mac: str = "") -> dict:
    target = target.strip()
    note = note.strip()
    mac = mac.strip()
    if not target:
        raise ValueError("Enter an IP address, network, host name, URL or MAC address.")
    if not exclude and not note:
        raise ValueError("Say why you're authorized to test it (e.g. 'my own router', 'client X, signed scope 12/2026').")
    host = scopelib.host_of(target)
    if target.startswith("*."):
        raise ValueError("Wildcards are not supported; add each host name.")
    pin = ""
    if scopelib.norm_mac(target):
        target = scopelib.norm_mac(target)
        if mac:
            raise ValueError("The target is already a MAC address; leave the device MAC field empty.")
        net = None
    else:
        net = scopelib._as_network(host)
        if net is None and not scopelib._valid_hostname(host):
            raise ValueError(f"{target!r} is not an IP address, network (CIDR), host name, URL or MAC address.")
    if mac:
        pin = scopelib.norm_mac(mac) or ""
        if not pin:
            raise ValueError(f"{mac!r} is not a MAC address (like 02:00:00:aa:bb:cc).")
        if exclude:
            raise ValueError("To exclude a device by MAC, put the MAC itself in the target field.")
        if net is None or net.num_addresses != 1 or net.version != 4 or "/" in target:
            raise ValueError("Only a single IPv4 address can be pinned to a device's MAC.")
    if net is not None and not exclude:
        if net.num_addresses > 65536:
            raise ValueError("That network is larger than a /16; add the smaller ranges you actually mean.")
        if net.is_unspecified or (net.network_address.is_loopback and net.num_addresses > 1):
            raise ValueError("That range can't be a target.")
    if until:
        try:
            if datetime.date.fromisoformat(until) < datetime.date.today():
                raise ValueError("The end date is in the past.")
        except ValueError as e:
            raise ValueError(str(e) if "past" in str(e) else "Use YYYY-MM-DD for the end date.") from None
    data = _raw()
    key = "exclude" if exclude else "targets"
    if any(_entry_value(r).lower() == target.lower() for r in data[key]):
        raise ValueError(f"{target} is already listed.")
    entry = {"target": target}
    if pin:
        entry["mac"] = pin
    if note:
        entry["note"] = note
    if until:
        entry["until"] = until
    entry["added"] = now()
    entry["added_by"] = actor
    data[key].append(entry)
    _write(data)
    return entry


def remove(target: str, exclude: bool) -> bool:
    data = _raw()
    key = "exclude" if exclude else "targets"
    before = len(data[key])
    data[key] = [r for r in data[key] if _entry_value(r).lower() != target.strip().lower()]
    if len(data[key]) == before:
        return False
    _write(data)
    return True


# --- temporary allowances (the user approves each one; they expire by themselves) -----------------------

import json
import time
import uuid

TEMP_FILE = SCOPE_DIR / "temp_allow.json"
TEMP_KINDS = {"target": "target", "name": "name only", "relay": "relay", "client": "vendor client use"}
TEMP_MAX_MINUTES = 480

REQUESTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS scope_requests (
  id TEXT PRIMARY KEY, created TEXT NOT NULL, actor TEXT, project TEXT, value TEXT NOT NULL, kind TEXT NOT NULL,
  minutes INTEGER NOT NULL, reason TEXT, status TEXT NOT NULL DEFAULT 'pending', decided TEXT, temp_id TEXT
);
"""


def _requests_table(con) -> None:
    con.executescript(REQUESTS_SCHEMA)
    if "device" not in {r[1] for r in con.execute("PRAGMA table_info(scope_requests)")}:
        con.execute("ALTER TABLE scope_requests ADD COLUMN device TEXT")  # a relay's device


def _temp_read() -> list[dict]:
    try:
        data = json.loads(TEMP_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in (data.get("entries") or []) if isinstance(e, dict)]


def _temp_write(entries: list[dict]) -> None:
    SCOPE_DIR.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=SCOPE_DIR, prefix=".temp-", suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"note": "Temporary allowances the user approved in the console; each ends at 'until' (Unix time). "
                           "Written only by the console.", "entries": entries}, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, TEMP_FILE)


def relay_check(value: str, device: str) -> tuple[str, str]:
    """A relay's upstream 'host:port' and its device (an in-scope device's IP), cleaned; or ValueError."""
    import ipaddress
    hp = scopelib.split_hostport(value)
    if not hp:
        raise ValueError("A relay's upstream is host:port, e.g. n-devs.tplinkcloud.com:443.")
    host, port = hp
    if not scopelib._valid_hostname(host):
        try:
            ipaddress.ip_address(host)
        except ValueError:
            raise ValueError(f"{host!r} is not a host name or IP address.")
    try:
        device = ipaddress.ip_address((device or "").strip()).compressed
    except ValueError:
        raise ValueError("A relay needs the device's IP address (the in-scope device whose traffic it carries).")
    if not scopelib.device_in_scope(device):
        raise ValueError(f"{device} is not an in-scope device; a relay carries only an in-scope device's own traffic.")
    return (f"[{host}]:{port}" if ":" in host else f"{host}:{port}"), device


def client_check(value: str) -> str:
    """A vendor host for client use: a host name, optionally :port (HTTPS; default 443). Not an address: vendor
    APIs have names, and the devices on your network are targets, not vendors."""
    v = (value or "").strip().lower()
    if "://" in v:
        v = v.split("://", 1)[1]
    v = v.split("/", 1)[0].rstrip(".")
    host, port = (scopelib.split_hostport(v) or ("", 0)) if ":" in v else (v, 443)
    if host and scopelib._as_network(host) is not None:
        raise ValueError(f"{host} is an address; vendor client use needs the vendor's host name (devices on your network are targets).")
    if not host or not scopelib._valid_hostname(host):
        raise ValueError("Vendor client use needs the vendor's host name, e.g. wap.tplinkcloud.com (optionally :port).")
    if host.endswith((".local", ".lan", ".home", ".internal", ".arpa")):
        raise ValueError(f"{host} is a local name; vendor client use is for a vendor's internet service.")
    return host if port == 443 else f"{host}:{port}"


def temp_check(value: str, kind: str) -> str:
    """The cleaned value, or ValueError with a plain reason."""
    value = (value or "").strip()
    if kind not in TEMP_KINDS:
        raise ValueError("Kind must be 'target', 'name', 'relay' or 'client'.")
    if not value:
        raise ValueError("Give the address or name.")
    if kind == "relay":
        return value
    if kind == "client":
        return client_check(value)
    if value.startswith("*."):
        raise ValueError("Wildcards are not supported; give each host name.")
    host = scopelib.host_of(value)
    if kind == "target" and scopelib.norm_mac(value):
        return scopelib.norm_mac(value)
    net = scopelib._as_network(host)
    if net is None and not scopelib._valid_hostname(host):
        raise ValueError(f"{value!r} is not an IP address, network, host name or URL.")
    if kind == "name" and net is not None and net.num_addresses != 1:
        raise ValueError("A name-only entry is one host name or one address, not a network.")
    return value


def temp_list() -> list[dict]:
    now_t = time.time()
    out = []
    for e in _temp_read():
        left = float(e.get("until") or 0) - now_t
        if left > 0:
            out.append({**e, "minutes_left": max(1, int(left // 60))})
    return out


def temp_add(value: str, kind: str, minutes: int, reason: str, actor: str, device: str = "") -> dict:
    value = temp_check(value, kind)
    if kind == "relay":
        value, device = relay_check(value, device)
    minutes = max(5, min(int(minutes or 60), TEMP_MAX_MINUTES))
    now_t = time.time()
    entries = [e for e in _temp_read() if float(e.get("until") or 0) > now_t]  # drop expired ones as we go
    entry = {"id": uuid.uuid4().hex[:10], "value": value, "kind": kind, "until": int(now_t + minutes * 60),
             "minutes": minutes, "reason": (reason or "").strip()[:300], "approved": now(), "by": actor}
    if kind == "relay":
        entry["device"] = device
    entries.append(entry)
    _temp_write(entries)
    return entry


def temp_remove(entry_id: str) -> dict | None:
    entries = _temp_read()
    hit = next((e for e in entries if e.get("id") == entry_id), None)
    if hit:
        _temp_write([e for e in entries if e.get("id") != entry_id])
    return hit


def request_add(con, value: str, kind: str, minutes: int, reason: str, actor: str, project: str, device: str = "") -> dict:
    """A model asks for a temporary allowance; the user approves or denies it in the console."""
    _requests_table(con)
    value = temp_check(value, kind)
    if kind == "relay":
        value, device = relay_check(value, device)
    minutes = max(5, min(int(minutes or 60), TEMP_MAX_MINUTES))
    dup = con.execute("SELECT id FROM scope_requests WHERE status='pending' AND value=? AND kind=?", (value, kind)).fetchone()
    if dup:
        return {"id": dup["id"], "duplicate": True}
    rid = uuid.uuid4().hex[:10]
    con.execute("INSERT INTO scope_requests(id, created, actor, project, value, kind, minutes, reason, device) VALUES(?,?,?,?,?,?,?,?,?)",
                (rid, now(), actor, project, value, kind, minutes, (reason or "").strip()[:500], device or None))
    return {"id": rid, "duplicate": False}


def requests_pending(con) -> list[dict]:
    _requests_table(con)
    return [dict(r) for r in con.execute("SELECT * FROM scope_requests WHERE status='pending' ORDER BY created")]


def request_decide(con, rid: str, approve: bool, minutes: int | None, actor: str) -> dict:
    _requests_table(con)
    r = con.execute("SELECT * FROM scope_requests WHERE id=?", (rid,)).fetchone()
    if not r:
        raise ValueError("No such request.")
    if r["status"] != "pending":
        raise ValueError(f"That request was already {r['status']}.")
    temp_id = None
    if approve:
        entry = temp_add(r["value"], r["kind"], minutes or r["minutes"], r["reason"] or "", actor, r["device"] or "")
        temp_id = entry["id"]
    con.execute("UPDATE scope_requests SET status=?, decided=?, temp_id=? WHERE id=?",
                ("approved" if approve else "denied", now(), temp_id, rid))
    return {**dict(r), "status": "approved" if approve else "denied", "temp_id": temp_id}
