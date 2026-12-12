"""ScopeLab scope: which targets the Kali tools may touch.

The scope file is scope/scope.yaml in the ScopeLab folder (mounted read-only at /etc/seclab/scope.yaml).
Only the user edits it. Used twice: by the tool server (a clear refusal before anything runs) and by
the firewall (the container cannot send to anything else, whatever a command does).

Devices can also be named by MAC address (on the LAN worker, which sees the network at layer 2):
- a MAC alone is a target wherever that device is: its current address comes from the worker's neighbour
  table (ARP heard on the network), and the worker's kernel is told to send that address's packets only to
  that MAC (a permanent neighbour entry), so a reused address can't reach another device;
- an IP with `mac:` is pinned: allowed only while the address belongs to that device (refused when the
  worker sees another device on it, and packets go only to that MAC);
- a MAC under `exclude:` is never touched, whatever address it has.
The Kali container on the PC sits behind Docker's network translation and can't see MACs: there, MAC
targets and pinned addresses are refused (use the LAN worker), and excluded MACs are blocked using the
worker's neighbour table, which the console copies next to the scope file.

Temporary allowances (temp_allow.json next to the scope file, written only by the console when the user approves
one; never by a tool): a "target" entry is in scope until it expires; a "name" entry may appear in commands as
plain text (a vendor's cloud server written back into a device, an NTP server) but is never a target and the
firewall never opens to it. On the LAN worker, the worker's own addresses are always allowed: the plug pointed back
at the worker reaches the lab, not another device.
A "relay" entry (LAN worker only) lets the relay process, running as its own 'relay' user, connect to one upstream
server (host:port) the user approved, carrying only one in-scope device's own connections there (for watching a
device talk to its cloud). The firewall opens that host and port to the relay user alone; nothing else in the lab
can reach it, and the upstream server is never a target.
A "client" entry (vendor client use) lets the console's vendor_request tool send plain HTTPS requests to one
approved vendor host (its app API, for the user's own account); the Kali firewall doesn't change for it and the
host is never a target (its name may appear in commands as text).
IPv6 (LAN worker only): the worker learns devices' IPv6 addresses (link-local and global) from the traffic it hears,
next to their IPv4 addresses, by MAC. A device in scope by IPv4 address, range, pin or MAC has its learned IPv6
addresses in scope too; an excluded MAC's IPv6 addresses are excluded.
Discovery (LAN worker only): queries to the broadcast and multicast discovery addresses may leave the worker on the
usual discovery ports only (SSDP/UPnP, mDNS, LLMNR, WS-Discovery, NetBIOS names, CoAP, TP-Link and Yeelight
discovery). They reach every device on that network, the way a phone app's discovery does, and carry nothing else.
"""

from __future__ import annotations

import datetime
import ipaddress
import json
import os
import re
import socket
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import yaml

SCOPE_FILE = os.environ.get("SCOPELAB_SCOPE_FILE", "/etc/seclab/scope.yaml")
# Where the ScopeLab folder is on the computer (SCOPELAB_HOST_DIR, set by the installer), for messages that name a
# file there. Inside the containers the same files are under /workspace, /etc/seclab and so on.
HOST_DIR = os.environ.get("SCOPELAB_HOST_DIR", "").strip().strip("'\"").rstrip("\\/")


def host_path(*parts: str) -> str:
    """A ScopeLab path as it is on the computer, for messages: host_path("workspace", "samples") gives
    C:\\Users\\you\\ScopeLab\\workspace\\samples on Windows, or <ScopeLab folder>/workspace/samples when the folder
    isn't known."""
    sep = "\\" if re.match(r"^[A-Za-z]:|^\\\\", HOST_DIR) else "/"
    base = re.sub(r"[\\/]+", lambda m: sep, HOST_DIR) if HOST_DIR else "<ScopeLab folder>"
    rel = sep.join(q for p in parts for q in re.split(r"[\\/]+", str(p)) if q)
    return base + (sep + rel if rel else "")


SCOPE_FILE_ON_PC = host_path("scope", "scope.yaml")
TEMP_FILE = os.environ.get("SCOPELAB_TEMP_FILE", os.path.join(os.path.dirname(SCOPE_FILE), "temp_allow.json"))

Network = ipaddress.IPv4Network | ipaddress.IPv6Network

# Addresses that never leave the container: always allowed.
LOCAL_NETS = [ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128")]
ANY_ADDRS = {"0.0.0.0", "::"}

_HOST_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_MAC = re.compile(r"^([0-9a-f]{2})([:-]?)([0-9a-f]{2})\2([0-9a-f]{2})\2([0-9a-f]{2})\2([0-9a-f]{2})\2([0-9a-f]{2})$", re.I)

# The worker's neighbour table (MAC <-> IP, from ARP heard on the network), written by its firewall process.
NEIGH_FILE = os.environ.get("SCOPELAB_NEIGH_FILE", "/run/seclab/neighbors.json")
NEIGH_TTL = 12 * 3600
LAYER2 = bool(os.environ.get("SCOPELAB_WORKER"))  # only the LAN worker sees MACs

# Discovery queries the LAN worker may send to everyone on its networks (UDP only; the firewall holds the ports).
DISCOVERY_GROUPS = {  # multicast group -> UDP ports
    "239.255.255.250": (1900, 3702, 1982),  # SSDP/UPnP, WS-Discovery, Yeelight
    "224.0.0.251": (5353,),  # mDNS / Bonjour
    "224.0.0.252": (5355,),  # LLMNR
    "224.0.1.187": (5683,),  # CoAP all nodes (Shelly CoIoT, some IoT hubs)
    "ff02::c": (1900, 3702),
    "ff02::fb": (5353,),
    "ff02::1:3": (5355,),
    "ff02::fd": (5683,),
}
DISCOVERY_BROADCAST_PORTS = (137, 1900, 3702, 9999, 20002)  # NetBIOS names, SSDP, WSD, TP-Link Kasa + newer discovery


def norm_mac(value) -> str | None:
    m = _MAC.match(str(value or "").strip())
    if not m:
        return None
    return ":".join(m.group(i) for i in (1, 3, 4, 5, 6, 7)).lower()


def neighbors() -> dict[str, dict]:
    """{ip: {"mac", "iface", "seen"}} for entries heard within NEIGH_TTL (empty off the worker)."""
    try:
        with open(NEIGH_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    cutoff = time.time() - NEIGH_TTL
    return {ip: e for ip, e in (data.get("ip") or {}).items() if e.get("seen", 0) >= cutoff and e.get("mac")}


def ips_of(mac: str, nb: dict | None = None) -> list[str]:
    nb = neighbors() if nb is None else nb
    return sorted(ip for ip, e in nb.items() if e["mac"] == mac)


def mac_of(ip: str, nb: dict | None = None) -> str | None:
    nb = neighbors() if nb is None else nb
    e = nb.get(ip)
    return e["mac"] if e else None


@dataclass
class Scope:
    networks: list[Network] = field(default_factory=list)
    hosts: set[str] = field(default_factory=set)
    exclude_networks: list[Network] = field(default_factory=list)
    exclude_hosts: set[str] = field(default_factory=set)
    macs: dict[str, str] = field(default_factory=dict)  # MAC targets: mac -> label
    pins: dict[str, str] = field(default_factory=dict)  # pinned addresses: ip -> mac
    exclude_macs: set[str] = field(default_factory=set)
    names: set[str] = field(default_factory=set)  # name-only: may appear in commands, never a target
    relays: list[dict] = field(default_factory=list)  # {"device", "host", "port", "until", "id"}: relay user only
    clients: list[dict] = field(default_factory=list)  # {"host", "port", "until", "id"}: vendor_request (console) only
    temp: list[str] = field(default_factory=list)  # temporary allowances in force, for display
    entries: list[str] = field(default_factory=list)  # for display
    expired: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.networks and not self.hosts and not self.macs and not self.pins


def host_of(target: str) -> str:
    """The host part of an IP, CIDR, hostname, host:port or URL, lower-cased."""
    t = target.strip()
    if "://" in t:
        try:
            return (urlsplit(t).hostname or "").lower().rstrip(".")
        except ValueError:
            return ""
    t = t.split("/", 1)[0] if not _looks_like_cidr(t) else t
    if t.startswith("["):  # [v6]:port
        return t[1:].split("]", 1)[0].lower()
    if t.count(":") == 1:  # host:port
        t = t.split(":", 1)[0]
    if ":" in t and "%" in t:  # an IPv6 address with its zone (fe80::1%iot0)
        t = t.split("%", 1)[0]
    return t.lower().rstrip(".")


def _looks_like_cidr(t: str) -> bool:
    try:
        ipaddress.ip_network(t, strict=False)
        return "/" in t
    except ValueError:
        return False


def _as_network(h: str) -> Network | None:
    try:
        return ipaddress.ip_network(h, strict=False)
    except ValueError:
        return None


def _valid_hostname(h: str) -> bool:
    return 0 < len(h) <= 253 and "." in h and all(_HOST_LABEL.match(p) for p in h.split("."))


def _parse_entry(raw, today: datetime.date, sc: Scope, exclude: bool) -> None:
    note = ""
    until = None
    pin_raw = None
    if isinstance(raw, dict):
        value = raw.get("target") or raw.get("host") or ""
        note = str(raw.get("note") or "")
        until = raw.get("until")
        pin_raw = raw.get("mac")
    else:
        value = raw
    if isinstance(value, int) or isinstance(pin_raw, int):
        sc.errors.append(f"{value}: a MAC address must be in quotes in the scope file")
        return
    value = str(value or "").strip()
    if not value:
        return
    if until is not None:
        try:
            until_date = until if isinstance(until, datetime.date) else datetime.date.fromisoformat(str(until))
        except ValueError:
            sc.errors.append(f"{value}: 'until' is not a date (use YYYY-MM-DD)")
            return
        if until_date < today:
            sc.expired.append(f"{value} (ended {until_date})")
            return
    label = value + (f"  ({note})" if note else "") + (f"  until {until}" if until else "")
    if value.startswith("*."):
        sc.errors.append(f"{value}: wildcards are not supported; list each host name")
        return
    mac = norm_mac(value)
    if mac:
        if exclude:
            sc.exclude_macs.add(mac)
        else:
            sc.macs[mac] = label
        sc.entries.append(("exclude " if exclude else "") + label + " [MAC]")
        return
    if pin_raw is not None:
        pin = norm_mac(pin_raw)
        net = _as_network(host_of(value))
        if not pin:
            sc.errors.append(f"{value}: mac {pin_raw!r} is not a MAC address")
            return
        if exclude or net is None or net.num_addresses != 1 or net.version != 4:
            sc.errors.append(f"{value}: only a single IPv4 address can be pinned to a MAC")
            return
        sc.pins[str(net.network_address)] = pin
        sc.entries.append(label + f"  [pinned to {pin}]")
        return
    host = host_of(value)
    net = _as_network(host)
    if net is not None:
        (sc.exclude_networks if exclude else sc.networks).append(net)
    elif _valid_hostname(host):
        (sc.exclude_hosts if exclude else sc.hosts).add(host)
    else:
        sc.errors.append(f"{value}: not an IP address, network or host name")
        return
    sc.entries.append(("exclude " if exclude else "") + label)


def load(path: str = SCOPE_FILE) -> Scope:
    sc = Scope()
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    except FileNotFoundError:
        sc.errors.append(f"scope file not found ({SCOPE_FILE_ON_PC})")
        return sc
    except yaml.YAMLError as e:
        sc.errors.append(f"scope file is not valid YAML: {e}")
        return sc
    if not isinstance(data, dict):
        sc.errors.append("scope file must have 'targets:' and optionally 'exclude:'")
        return sc
    today = datetime.date.today()
    for key, exclude in (("targets", False), ("exclude", True)):
        items = data.get(key) or []
        if not isinstance(items, list):
            sc.errors.append(f"'{key}' must be a list")
            continue
        for raw in items:
            _parse_entry(raw, today, sc, exclude)
    _load_temp(sc, today)
    return sc


def temp_entries(path: str | None = None) -> list[dict]:
    """The temporary allowances in force now (expired ones are left out)."""
    try:
        with open(path or TEMP_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    now = time.time()
    return [e for e in (data.get("entries") or []) if isinstance(e, dict) and float(e.get("until") or 0) > now
            and e.get("kind") in ("target", "name", "relay", "client") and str(e.get("value") or "").strip()]


def split_hostport(value: str) -> tuple[str, int] | None:
    """'host:port', 'IPv4:port' or '[IPv6]:port' -> (host, port); None if there's no valid port."""
    v = (value or "").strip().lower()
    if "://" in v:
        parts = urlsplit(v)
        host, port = (parts.hostname or ""), parts.port
    elif v.startswith("["):
        host, _, rest = v[1:].partition("]")
        port = int(rest[1:]) if rest.startswith(":") and rest[1:].isdigit() else None
    else:
        host, _, port_s = v.rpartition(":")
        port = int(port_s) if port_s.isdigit() else None
    if not host or not port or not 0 < port < 65536:
        return None
    return host.rstrip("."), port


def _load_temp(sc: Scope, today: datetime.date) -> None:
    for e in temp_entries():
        value = str(e["value"]).strip()
        until = datetime.datetime.fromtimestamp(float(e["until"]), datetime.timezone.utc).strftime("%H:%M UTC")
        if e["kind"] == "name":
            host = host_of(value)
            if host:
                sc.names.add(host)
                sc.temp.append(f"{value} (name only, until {until})")
            continue
        if e["kind"] == "client":
            hp = split_hostport(value) if ":" in value else (value.lower().rstrip("."), 443)
            if hp:
                sc.clients.append({"host": hp[0], "port": hp[1], "until": float(e["until"]), "id": e.get("id")})
                sc.names.add(hp[0])
                sc.temp.append(f"vendor client use of {hp[0]}:{hp[1]} over HTTPS (until {until})")
            continue
        if e["kind"] == "relay":
            hp = split_hostport(value)
            device = str(e.get("device") or "").strip()
            if hp and device:
                sc.relays.append({"device": device, "host": hp[0], "port": hp[1], "until": float(e["until"]),
                                  "id": e.get("id")})
                sc.names.add(hp[0])  # the upstream may be named in commands (dig, notes); it's never a target
                sc.temp.append(f"relay {device}'s own traffic -> {hp[0]}:{hp[1]} (until {until})")
            continue
        before = len(sc.entries)
        _parse_entry({"target": value, "note": f"temporary, until {until}"}, today, sc, False)
        if len(sc.entries) > before:
            sc.temp.append(f"{value} (target, until {until})")


_own: tuple[float, set[str]] = (0.0, set())


def own_addresses() -> set[str]:
    """This machine's own interface addresses (the LAN worker's lan0/iot0/mgmt0), cached for a minute."""
    global _own
    if time.time() - _own[0] < 60:
        return _own[1]
    found: set[str] = set()
    try:
        import subprocess
        out = subprocess.run(["ip", "-o", "addr", "show"], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            parts = line.split()
            if "inet" in parts or "inet6" in parts:
                i = parts.index("inet") if "inet" in parts else parts.index("inet6")
                found.add(parts[i + 1].split("/", 1)[0].split("%", 1)[0])
    except Exception:
        pass
    _own = (time.time(), found)
    return found


_brd: tuple[float, set[str]] = (0.0, set())


def own_broadcasts() -> set[str]:
    """255.255.255.255 and the broadcast address of each of this machine's IPv4 networks, cached for a minute."""
    global _brd
    if time.time() - _brd[0] < 60:
        return _brd[1]
    found = {"255.255.255.255"}
    try:
        import subprocess
        out = subprocess.run(["ip", "-o", "-4", "addr", "show"], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            parts = line.split()
            if "brd" in parts:
                found.add(parts[parts.index("brd") + 1])
    except Exception:
        pass
    _brd = (time.time(), found)
    return found


def discovery_address(ip) -> str:
    """'' or why this address is a discovery address the LAN worker may send queries to."""
    s = ip.compressed if hasattr(ip, "compressed") else str(ip)
    if s in DISCOVERY_GROUPS:
        return f"{s} is a discovery multicast group (only UDP {', '.join(map(str, DISCOVERY_GROUPS[s]))} leaves the worker)"
    if s in own_broadcasts():
        return (f"{s} is a broadcast address (only discovery queries, UDP "
                f"{', '.join(map(str, DISCOVERY_BROADCAST_PORTS))}, leave the worker)")
    return ""


def scope_v6(sc: Scope, nb: dict | None = None) -> dict[str, tuple[str, str]]:
    """The learned IPv6 addresses of in-scope devices: {ipv6: (the device's IPv4 address or MAC, its MAC)}. A device
    is in scope by an IPv4 address or range, a pin or a MAC target; excluded MACs and addresses never count."""
    if not LAYER2:
        return {}
    nb = neighbors() if nb is None else nb
    devices: dict[str, str] = {}  # mac -> what put it in scope
    for ip_s, e in nb.items():
        try:
            ip = ipaddress.ip_address(ip_s)
        except ValueError:
            continue
        if ip.version == 4 and not _in(ip, sc.exclude_networks) and (
                (ip_s in sc.pins and sc.pins[ip_s] == e["mac"]) or (_in(ip, sc.networks) and ip_s not in sc.pins)):
            devices.setdefault(e["mac"], ip_s)
    for mac in sc.macs:
        devices.setdefault(mac, mac)
    out: dict[str, tuple[str, str]] = {}
    for mac, label in devices.items():
        if mac in sc.exclude_macs:
            continue
        for a in ips_of(mac, nb):
            try:
                ip6 = ipaddress.ip_address(a)
            except ValueError:
                continue
            if ip6.version == 6 and not _in(ip6, sc.exclude_networks):
                out[ip6.compressed] = (label, mac)
    return out


def device_in_scope(ip: str, sc: Scope | None = None) -> bool:
    """Is this single address an in-scope device, by its address or as the current address of an in-scope MAC
    (whatever machine asks; used to check a relay's device)?"""
    sc = sc or load()
    try:
        addr = ipaddress.ip_address(str(ip).strip())
    except ValueError:
        return False
    if _in(addr, sc.exclude_networks):
        return False
    if addr.compressed in sc.pins or _in(addr, sc.networks):
        return True
    nb = neighbors()
    return any(addr.compressed in ips_of(m, nb) for m in sc.macs)


def relay_for(device: str, host: str, port: int, sc: Scope | None = None) -> dict | None:
    """The approved relay allowance for this device and upstream, if one is in force."""
    sc = sc or load()
    host = host.lower().rstrip(".")
    for r in sc.relays:
        if r["device"] == device and r["host"] == host and r["port"] == int(port):
            return r
    return None


def resolve(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return []
    return sorted({i[4][0] for i in infos})


def _in(ip: ipaddress._BaseAddress, nets: list[Network]) -> bool:
    return any(ip.version == n.version and ip in n for n in nets)


def _check_ip(ip, host: str, sc: Scope, nb: dict) -> tuple[bool, str] | None:
    """The MAC rules for one address: a verdict, or None to fall through to the address rules."""
    ip_s = str(ip)
    seen = mac_of(ip_s, nb)
    if seen and seen in sc.exclude_macs:
        return False, f"{host} is currently {seen}, a device excluded in the scope file"
    if ip_s in sc.pins:
        pin = sc.pins[ip_s]
        if not LAYER2:
            return False, (f"{host} is pinned to the device {pin}, and only the LAN worker can check which device has "
                           "the address: use the kali-lan tools for it")
        if seen and seen != pin:
            return False, f"{host} now belongs to {seen}, not the pinned device {pin}: refused"
        return True, f"{host} is in scope, pinned to {pin} (its packets go only to that device)"
    if LAYER2:
        for mac in sc.macs:
            if ip_s in ips_of(mac, nb):
                return True, f"{host} is in scope as the current address of {mac}"
    return None


def check(target: str, sc: Scope | None = None) -> tuple[bool, str]:
    """(allowed, reason). Reason names the target and why, for the model and the audit log."""
    sc = sc or load()
    if (mac := norm_mac(target)):
        if mac in sc.exclude_macs:
            return False, f"{mac} is excluded in the scope file"
        if mac in sc.macs and not LAYER2:
            return False, f"{mac} is in scope by MAC, which only the LAN worker can use: use the kali-lan tools"
        if mac in sc.macs:
            ips = ips_of(mac)
            return (True, f"{mac} is in scope; its address now: {', '.join(ips)}") if ips else (
                False, f"{mac} is in scope but its address isn't known yet (passive_discover on kali-lan finds it)")
        return False, f"{mac} is not in scope"
    host = host_of(target)
    if not host:
        return False, f"could not read a host from {target!r}"
    if host in ANY_ADDRS or host == "localhost":
        return True, f"{host} is local to the tool container"
    if host in sc.names:
        return False, (f"{host} is allowed by name only (it may appear in commands as text, e.g. written into a "
                       "device's settings); the lab never connects to it")
    net = _as_network(host)
    if net is not None:
        if net.num_addresses == 1:
            ip = net.network_address
            if _in(ip, LOCAL_NETS):
                return True, f"{host} is local to the tool container"
            if LAYER2 and ip.compressed in own_addresses():
                return True, f"{host} is this worker's own address (the lab itself, not another device)"
            if LAYER2 and (why := discovery_address(ip)):
                return True, why
            if LAYER2 and ip.version == 6 and not _in(ip, sc.exclude_networks):
                nb6 = neighbors()
                seen6 = mac_of(ip.compressed, nb6)
                if seen6 and seen6 in sc.exclude_macs:
                    return False, f"{host} belongs to {seen6}, a device excluded in the scope file"
                if (dev := scope_v6(sc, nb6).get(ip.compressed)):
                    return True, f"{host} is an IPv6 address of the in-scope device {dev[0]} ({dev[1]}), learned from its traffic"
            if _in(ip, sc.exclude_networks):
                return False, f"{host} is excluded in the scope file"
            nb = neighbors() if (sc.macs or sc.pins or sc.exclude_macs) else {}
            verdict = _check_ip(ip, host, sc, nb)
            if verdict is not None and (not verdict[0] or ip.compressed in sc.pins or not _in(ip, sc.networks)):
                return verdict
            if _in(ip, sc.networks):
                return True, f"{host} is in scope"
            return False, f"{host} is not in scope"
        if any(net.version == s.version and net.subnet_of(s) for s in sc.networks):
            for ex in sc.exclude_networks:
                if ex.version == net.version and net.overlaps(ex):
                    return False, f"{host} overlaps the excluded {ex}; scan a range that leaves it out"
            return True, f"{host} is inside the scope"
        return False, f"{host} is not entirely inside the scope"
    if host in sc.exclude_hosts:
        return False, f"{host} is excluded in the scope file"
    ips = resolve(host)
    nb = neighbors() if sc.exclude_macs else {}
    for ip_s in ips:
        ip = ipaddress.ip_address(ip_s.split("%", 1)[0])
        if _in(ip, sc.exclude_networks):
            return False, f"{host} resolves to {ip}, which is excluded"
        if (seen := mac_of(str(ip), nb)) and seen in sc.exclude_macs:
            return False, f"{host} resolves to {ip}, currently {seen}, a device excluded in the scope file"
    if host in sc.hosts:
        return True, f"{host} is in scope"
    if ips and all(_in(ipaddress.ip_address(i.split("%", 1)[0]), sc.networks + LOCAL_NETS) for i in ips):
        return True, f"{host} resolves to in-scope addresses ({', '.join(ips)})"
    if not ips:
        return False, f"{host} is not in scope (and does not resolve)"
    return False, f"{host} is not in scope (resolves to {', '.join(ips)})"


# --- finding targets inside free-form command text ---------------------------------------------

_URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s'\"<>`|;)]+", re.I)
_IPV4 = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?(?![\w.])")
# Any colon-hex token with at least two colons (fe80::2, 2001:db8::5, ::1), an optional zone (%iot0) and prefix; each
# is confirmed with ipaddress below, so clock times and MAC addresses don't count.
_IPV6 = re.compile(r"(?<![\w:.])([0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7})(?:%[\w.-]+)?(?:/(\d{1,3}))?(?![\w:])", re.I)
_HOST = re.compile(r"(?<![\w@/.\-=])((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62})(?::\d{1,5})?(?![\w\-/])", re.I)

# Last labels that are far more likely a file name than a domain in a command line.
FILE_EXTS = set(
    """txt xml json csv log gz tgz bz2 xz zip 7z rar tar py pyc sh bash ps1 md rst html htm js mjs css
    yaml yml conf cfg ini toml lock pcap pcapng cap nse lst list out bin img elf so exe dll sys jar war
    pdf png jpg jpeg gif svg ico db sqlite sqlite3 sql key pem crt cer der csr p12 pfx rules nmap gnmap
    hash hashes pot rb pl pm lua c h cc cpp hpp go rs ts php asp aspx jsp bak old orig tmp dat iso apk
    ipa deb rpm whl egg msi dmg vmdk qcow2 raw hex srec fw rom mp3 mp4 wav doc docx xls xlsx ppt pptx
    o a ko dtb uimage zst lz4 lzma cpio squashfs jffs2 ubi yara sig asc gpg env service socket timer""".split()
)


def targets_in_text(text: str) -> list[str]:
    """Every IP, network, URL host or host name found in a command line (best effort).

    The firewall is the real boundary; this only turns obvious out-of-scope targets into a clear
    refusal instead of a timeout."""
    found: list[str] = []
    for m in _URL.finditer(text):
        h = host_of(m.group(0))
        if h:
            found.append(h)
    stripped = _URL.sub(" ", text)
    for m in _IPV4.finditer(stripped):
        octets = m.group(1).split(".")
        if all(0 <= int(o) <= 255 for o in octets):
            found.append(m.group(1) + (f"/{m.group(2)}" if m.group(2) else ""))
    for m in _IPV6.finditer(stripped):
        cand = m.group(1)
        try:
            ipaddress.ip_address(cand)
        except ValueError:
            continue
        found.append(cand + (f"/{m.group(2)}" if m.group(2) else ""))
    for m in _HOST.finditer(stripped):
        h = m.group(1).lower()
        if h.rsplit(".", 1)[-1] in FILE_EXTS:
            continue
        if _IPV4.fullmatch(h):
            continue
        found.append(h)
    seen: set[str] = set()
    out = []
    for f in found:
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def check_text(text: str, sc: Scope | None = None) -> tuple[bool, list[str], list[str]]:
    """(all allowed, allowed reasons, refused reasons) for every target found in text."""
    sc = sc or load()
    ok_reasons, bad_reasons = [], []
    for t in targets_in_text(text):
        host = host_of(t)
        if host in sc.names:
            ok_reasons.append(f"{host} appears as text only (allowed by name; the firewall still never opens to it)")
            continue
        if _as_network(host) is None and host not in sc.hosts and not resolve(host):
            # A dotted word that isn't a reachable name (urllib.request, $host, ...): nothing to refuse here;
            # if it does turn into an address at run time, the firewall decides.
            continue
        allowed, reason = check(t, sc)
        (ok_reasons if allowed else bad_reasons).append(reason)
    return not bad_reasons, ok_reasons, bad_reasons
