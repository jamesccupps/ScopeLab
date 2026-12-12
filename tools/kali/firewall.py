"""ScopeLab firewall: the Kali container may only send to targets in the scope file.

Runs as root at container start (--once, fail closed) and then in the background (--loop), re-reading
the scope file every few seconds and re-resolving host names every 5 minutes. Tools run as an
unprivileged user and cannot change these rules.

Allowed out: loopback, replies to connections made to this container (LibreChat, Claude Code), Docker's
DNS servers, and the scope. Everything else is rejected.

On the LAN worker (SCOPELAB_WORKER set; the container shares the VM's network) it also keeps the neighbour
table for MAC targets: it listens to ARP on the network (sending nothing) and reads the kernel's ARP cache,
writes /run/seclab/neighbors.json, allows the current addresses of MAC targets, blocks those of excluded
MACs, and gives every pinned or MAC-target address a permanent neighbour entry, so the kernel delivers its
packets only to that MAC.
"""

from __future__ import annotations

import datetime
import hashlib
import ipaddress
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time

import scope as scopelib

STATUS_FILE = "/run/seclab/firewall.json"
LAN_IFACES = [i for i in os.environ.get("SCOPELAB_LAN_IFACE", "").split(",") if i]
RESOLV = "/etc/resolv.conf"
RECHECK_SECONDS = 5
RESOLVE_EVERY_SECONDS = 300


def dns_servers() -> tuple[list[str], list[str]]:
    """Docker's upstream DNS servers (its embedded resolver forwards from inside this container)."""
    warnings: list[str] = []
    servers: list[str] = []
    try:
        text = open(RESOLV, encoding="utf-8").read()
    except OSError:
        return [], ["could not read /etc/resolv.conf"]
    m = re.search(r"ExtServers:\s*\[([^\]]*)\]", text)
    if m:
        for part in re.split(r"[\s,]+", m.group(1)):
            part = part.strip()
            part = re.sub(r"^host\((.*)\)$", r"\1", part)
            try:
                servers.append(str(ipaddress.ip_address(part)))
            except ValueError:
                pass
    for line in text.splitlines():
        if line.startswith("nameserver"):
            ip = line.split()[1] if len(line.split()) > 1 else ""
            try:
                if not ipaddress.ip_address(ip).is_loopback:
                    servers.append(ip)
            except ValueError:
                pass
    # On the LAN worker the container shares the VM's network: systemd-resolved forwards to the LAN's DNS server.
    try:
        for line in open("/run/systemd/resolve/resolv.conf", encoding="utf-8"):
            if line.startswith("nameserver"):
                ip = line.split()[1]
                if not ipaddress.ip_address(ip).is_loopback:
                    servers.append(ip)
    except (OSError, ValueError, IndexError):
        pass
    if not servers:
        warnings.append("Docker's upstream DNS server was not found; DNS is allowed to any server on port 53")
    return sorted(set(servers)), warnings


def build(sc: scopelib.Scope, nb: dict | None = None) -> tuple[str, str, dict]:
    allowed: dict[int, list[str]] = {4: [], 6: []}
    excluded: dict[int, list[str]] = {4: [], 6: []}
    shown_allowed, shown_excluded, warnings = [], [], []
    nb = nb or {}

    for mac in sorted(sc.macs):
        if not scopelib.LAYER2:
            shown_allowed.append(f"{mac}: blocked here (MAC targets work only on the LAN worker)")
            continue
        ips = scopelib.ips_of(mac, nb)
        for ip in ips:
            allowed[ipaddress.ip_address(ip).version].append(ip)
        shown_allowed.append(f"{mac} -> {', '.join(ips) or 'address not seen yet'}")
    for ip, mac in sorted(sc.pins.items()):
        seen = scopelib.mac_of(ip, nb)
        if not scopelib.LAYER2:
            shown_allowed.append(f"{ip} pinned to {mac}: blocked here (only the LAN worker can check the device)")
        elif seen and seen != mac:
            shown_allowed.append(f"{ip} pinned to {mac}: BLOCKED, the address now belongs to {seen}")
        else:
            allowed[4].append(ip)
            shown_allowed.append(f"{ip} pinned to {mac}" + ("" if seen else " (not heard yet)"))
    for mac in sorted(sc.exclude_macs):
        ips = scopelib.ips_of(mac, nb)
        for ip in ips:
            excluded[ipaddress.ip_address(ip).version].append(ip)
        shown_excluded.append(f"{mac} -> {', '.join(ips) or 'address not seen yet'}")

    for net in sc.networks:
        allowed[net.version].append(str(net))
        shown_allowed.append(str(net))
    v6 = scopelib.scope_v6(sc, nb)
    for ip6, (label, mac) in sorted(v6.items()):
        if ip6 not in allowed[6]:
            allowed[6].append(ip6)
    by_dev: dict[str, list[str]] = {}
    for ip6, (label, mac) in v6.items():
        by_dev.setdefault(f"{label} ({mac})", []).append(ip6)
    for dev, addrs in sorted(by_dev.items()):
        shown_allowed.append(f"{dev} IPv6, learned from its traffic: {', '.join(sorted(addrs))}")
    for net in sc.exclude_networks:
        excluded[net.version].append(str(net))
        shown_excluded.append(str(net))
    for host in sorted(sc.hosts):
        ips = scopelib.resolve(host)
        if not ips:
            warnings.append(f"{host} does not resolve right now; nothing allowed for it until it does")
        for ip in ips:
            addr = ipaddress.ip_address(ip.split("%", 1)[0])
            allowed[addr.version].append(str(addr))
        shown_allowed.append(f"{host} -> {', '.join(ips) or 'unresolved'}")
    for host in sorted(sc.exclude_hosts):
        ips = scopelib.resolve(host)
        for ip in ips:
            addr = ipaddress.ip_address(ip.split("%", 1)[0])
            excluded[addr.version].append(str(addr))
        shown_excluded.append(f"{host} -> {', '.join(ips) or 'unresolved'}")

    # Approved relays (LAN worker only): the relay user, and only it, may reach each upstream host on its port.
    relay_rules: dict[int, list[str]] = {4: [], 6: []}
    shown_relays: list[str] = []
    if scopelib.LAYER2:
        for r in sc.relays:
            ips = scopelib.resolve(r["host"])
            opened = []
            for ip in ips:
                addr = ipaddress.ip_address(ip.split("%", 1)[0])
                if scopelib._in(addr, sc.exclude_networks):
                    warnings.append(f"relay upstream {r['host']} resolves to {addr}, which is excluded: not opened")
                    continue
                relay_rules[addr.version].append(
                    f"-A OUTPUT -m owner --uid-owner relay -d {addr} -p tcp --dport {int(r['port'])} -j ACCEPT")
                opened.append(str(addr))
            if not ips:
                warnings.append(f"relay upstream {r['host']} does not resolve right now; nothing opened for it")
            shown_relays.append(f"{r['device']} -> {r['host']}:{r['port']} for the relay user only "
                                f"({', '.join(opened) or 'nothing opened'})")
    elif sc.relays:
        shown_relays.append("relays run only on the LAN worker; none opened here")

    dns, dns_warn = dns_servers()
    warnings += dns_warn

    def ruleset(version: int) -> str:
        reject = "icmp-admin-prohibited" if version == 4 else "icmp6-adm-prohibited"
        lines = [
            "*filter",
            ":INPUT ACCEPT [0:0]",
            ":FORWARD DROP [0:0]",
            ":OUTPUT DROP [0:0]",
            ":SCOPELAB_SCOPE - [0:0]",
            "-A OUTPUT -o lo -j ACCEPT",
            "-A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
        ]
        v_dns = [d for d in dns if ipaddress.ip_address(d).version == version]
        if v_dns:
            for d in v_dns:
                lines += [f"-A OUTPUT -d {d} -p udp --dport 53 -j ACCEPT", f"-A OUTPUT -d {d} -p tcp --dport 53 -j ACCEPT"]
        elif not dns:
            lines += ["-A OUTPUT -p udp --dport 53 -j ACCEPT", "-A OUTPUT -p tcp --dport 53 -j ACCEPT"]
        # The LAN worker shares the VM's network: its DHCP client must keep renewing its lease.
        if version == 4:
            lines.append("-A OUTPUT -p udp --sport 68 --dport 67 -j ACCEPT")
        # IPv6 needs neighbour discovery (its ARP) and multicast listener reports to work at all (LAN worker).
        if version == 6 and scopelib.LAYER2:
            for t in ("router-solicitation", "neighbour-solicitation", "neighbour-advertisement", "143"):
                lines.append(f"-A OUTPUT -p ipv6-icmp --icmpv6-type {t} -j ACCEPT")
        lines += relay_rules[version]
        # Discovery queries (LAN worker): broadcast and the discovery multicast groups, discovery UDP ports only.
        if scopelib.LAYER2:
            if version == 4:
                ports = ",".join(map(str, scopelib.DISCOVERY_BROADCAST_PORTS))
                lines.append(f"-A OUTPUT -p udp -m addrtype --dst-type BROADCAST -m multiport --dports {ports} -j ACCEPT")
            for group, gports in scopelib.DISCOVERY_GROUPS.items():
                if ipaddress.ip_address(group).version == version:
                    lines.append(f"-A OUTPUT -d {group} -p udp -m multiport --dports {','.join(map(str, gports))} -j ACCEPT")
        lines.append("-A OUTPUT -j SCOPELAB_SCOPE")
        for ex in excluded[version]:
            lines.append(f"-A SCOPELAB_SCOPE -d {ex} -j RETURN")
        for a in allowed[version]:
            lines.append(f"-A SCOPELAB_SCOPE -d {a} -j ACCEPT")
        lines += [f"-A OUTPUT -p tcp -j REJECT --reject-with tcp-reset", f"-A OUTPUT -j REJECT --reject-with {reject}", "COMMIT", ""]
        return "\n".join(lines)

    status = {
        "allowed": shown_allowed,
        "excluded": shown_excluded,
        "expired": sc.expired,
        "temporary": sc.temp,  # temporary allowances in force (targets are in "allowed" too; names never are)
        "relays": shown_relays,
        "discovery": ("discovery queries to broadcast and multicast, discovery ports only" if scopelib.LAYER2 else "not here (LAN worker only)"),
        "dns_servers": dns,
        "warnings": warnings,
        "errors": sc.errors,
    }
    return ruleset(4), ruleset(6), status


DENY_ALL = {
    4: "*filter\n:INPUT ACCEPT [0:0]\n:FORWARD DROP [0:0]\n:OUTPUT DROP [0:0]\n-A OUTPUT -o lo -j ACCEPT\n"
    "-A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT\nCOMMIT\n",
    6: "*filter\n:INPUT ACCEPT [0:0]\n:FORWARD DROP [0:0]\n:OUTPUT DROP [0:0]\n-A OUTPUT -o lo -j ACCEPT\n"
    "-A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT\nCOMMIT\n",
}


def restore(version: int, text: str) -> str | None:
    cmd = "iptables-restore" if version == 4 else "ip6tables-restore"
    r = subprocess.run([cmd], input=text, text=True, capture_output=True)
    return None if r.returncode == 0 else (r.stderr.strip() or f"{cmd} failed ({r.returncode})")


def write_status(status: dict) -> None:
    os.makedirs(os.path.dirname(STATUS_FILE), exist_ok=True)
    status["applied_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    tmp = STATUS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(status, f, indent=1)
    os.chmod(tmp, 0o644)
    os.replace(tmp, STATUS_FILE)


def _route_dev(ip: str) -> str:
    out = subprocess.run(["ip", "-o", "route", "get", ip], capture_output=True, text=True).stdout.split()
    if "via" in out:  # not on a network this machine is on: no neighbour entry possible
        return ""
    return out[out.index("dev") + 1] if "dev" in out else ""


_pinned: dict[str, tuple[str, str]] = {}  # ip -> (mac, dev) entries this process installed


def apply_pins(sc: scopelib.Scope, nb: dict, warnings: list[str]) -> None:
    """Permanent neighbour entries: packets for a pinned or MAC-target address go only to that MAC."""
    if not scopelib.LAYER2:
        return
    want: dict[str, str] = {}
    for mac in sc.macs:
        for ip in scopelib.ips_of(mac, nb):
            want[ip] = mac
    for ip, mac in sc.pins.items():
        seen = scopelib.mac_of(ip, nb)
        if not seen or seen == mac:
            want[ip] = mac
    for ip, (mac, dev) in list(_pinned.items()):
        if want.get(ip) != mac:
            subprocess.run(["ip", "neigh", "del", ip, "dev", dev], capture_output=True)
            del _pinned[ip]
    for ip, mac in want.items():
        if ip in _pinned:
            continue
        dev = (nb.get(ip) or {}).get("iface", "") if ":" in ip else _route_dev(ip)  # IPv6: where it was heard
        if not dev:
            warnings.append(f"{ip}: not on a network the worker is on, so it can't be tied to {mac}")
            continue
        r = subprocess.run(["ip", "neigh", "replace", ip, "lladdr", mac, "nud", "permanent", "dev", dev], capture_output=True, text=True)
        if r.returncode == 0:
            _pinned[ip] = (mac, dev)
        else:
            warnings.append(f"{ip}: could not tie it to {mac}: {r.stderr.strip()[:120]}")


def apply_once() -> bool:
    sc = scopelib.load()
    nb = scopelib.neighbors()
    v4, v6, status = build(sc, nb)
    apply_pins(sc, nb, status["warnings"])
    err4 = restore(4, v4)
    if err4:
        # Never leave the container open: fall back to sending nothing at all.
        restore(4, DENY_ALL[4])
        status["errors"].append(f"IPv4 rules failed, everything is blocked: {err4}")
    err6 = restore(6, v6)
    if err6:
        if restore(6, DENY_ALL[6]):
            status["warnings"].append(f"IPv6 rules could not be set ({err6}); the container has no IPv6 route")
        else:
            status["errors"].append(f"IPv6 scope rules failed, IPv6 is blocked: {err6}")
    write_status(status)
    return err4 is None


# --- the neighbour table (LAN worker) -------------------------------------------------------------------

_table: dict[str, dict] = {}
_lock = threading.Lock()
_dirty = threading.Event()


def _skip_iface(name: str) -> bool:
    return name == "lo" or name.startswith(("docker", "veth", "br-")) or (bool(LAN_IFACES) and name not in LAN_IFACES)


def _note(ip: str, mac: str, iface: str) -> None:
    if ip in ("0.0.0.0", "") or mac in ("00:00:00:00:00:00", "ff:ff:ff:ff:ff:ff"):
        return
    with _lock:
        old = _table.get(ip)
        _table[ip] = {"mac": mac, "iface": iface, "seen": time.time()}
    if not old or old["mac"] != mac:
        _dirty.set()


def _sniff_arp() -> None:
    """Listen to ARP on the network (receive only) and note which MAC speaks for which address."""
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(0x0806))
    while True:
        data, addr = s.recvfrom(2048)
        if _skip_iface(addr[0]) or len(data) < 42:
            continue
        htype, ptype, hlen, plen = struct.unpack("!HHBB", data[14:20])
        if (htype, ptype, hlen, plen) != (1, 0x0800, 6, 4):
            continue
        _note(socket.inet_ntoa(data[28:32]), ":".join(f"{b:02x}" for b in data[22:28]), addr[0])


def _sniff_ipv6() -> None:
    """Listen to IPv6 on the network (receive only) and note which MAC sends from which IPv6 address (link-local
    and global; neighbour discovery, mDNS and the like give every device's addresses away)."""
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(0x86DD))
    while True:
        data, addr = s.recvfrom(2048)
        if _skip_iface(addr[0]) or len(data) < 54 or addr[2] == 4:  # 4: PACKET_OUTGOING, our own
            continue
        if data[14] >> 4 != 6:
            continue
        src = ipaddress.IPv6Address(data[22:38])
        if src.is_unspecified or src.is_multicast or src.is_loopback:
            continue
        _note(src.compressed, ":".join(f"{b:02x}" for b in data[6:12]), addr[0])


def _read_ipv6_cache() -> None:
    """The kernel's own IPv6 neighbour cache, without permanent entries this process installed."""
    out = subprocess.run(["ip", "-6", "neigh", "show"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = line.split()
        if "lladdr" in parts and "dev" in parts and "PERMANENT" not in parts and "FAILED" not in parts:
            dev = parts[parts.index("dev") + 1]
            if not _skip_iface(dev):
                try:
                    _note(ipaddress.IPv6Address(parts[0].split("%", 1)[0]).compressed, parts[parts.index("lladdr") + 1].lower(), dev)
                except ValueError:
                    pass


def _read_arp_cache() -> None:
    """The kernel's own ARP cache, without the permanent entries this process installed."""
    try:
        lines = open("/proc/net/arp", encoding="utf-8").read().splitlines()[1:]
    except OSError:
        return
    for line in lines:
        parts = line.split()
        if len(parts) >= 6 and not _skip_iface(parts[5]):
            flags = int(parts[2], 16)
            if flags & 0x2 and not flags & 0x4:  # complete, not permanent
                _note(parts[0], parts[3].lower(), parts[5])


def _write_table() -> None:
    with _lock:
        data = {"ip": dict(_table), "written": time.time()}
    tmp = scopelib.NEIGH_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o644)
    os.replace(tmp, scopelib.NEIGH_FILE)


def neighbour_keeper() -> None:
    for name in [i for i in LAN_IFACES]:  # leftovers from a previous run of this container
        subprocess.run(["ip", "neigh", "flush", "nud", "permanent", "dev", name], capture_output=True)
    threading.Thread(target=_sniff_arp, daemon=True).start()
    threading.Thread(target=_sniff_ipv6, daemon=True).start()
    last_write = 0.0
    while True:
        _read_arp_cache()
        _read_ipv6_cache()
        if _dirty.is_set() or time.time() - last_write > 60:
            _dirty.clear()
            try:
                _write_table()
                last_write = time.time()
            except OSError:
                pass
        time.sleep(3)


def neighbour_digest(sc: scopelib.Scope) -> str:
    """What the rules depend on from the neighbour table: the addresses of the MACs that matter, and (LAN worker)
    the IPv6 addresses learned for in-scope devices."""
    if not (sc.macs or sc.pins or sc.exclude_macs or scopelib.LAYER2):
        return ""
    nb = scopelib.neighbors()
    parts: list = [(m, scopelib.ips_of(m, nb)) for m in sorted(set(sc.macs) | sc.exclude_macs)]
    parts += [(ip, scopelib.mac_of(ip, nb)) for ip in sorted(sc.pins)]
    if scopelib.LAYER2:
        parts.append(sorted(scopelib.scope_v6(sc, nb).items()))
    return json.dumps(parts)


def file_hash() -> str:
    """What the rules depend on from files: the scope file, plus the temporary allowances in force right now (so a
    new one applies within seconds and an expired one is closed again by itself)."""
    try:
        with open(scopelib.SCOPE_FILE, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
    except OSError:
        h = "missing"
    temp = sorted((str(e.get("value")), str(e.get("kind")), str(e.get("until"))) for e in scopelib.temp_entries())
    return h + ("|" + hashlib.sha256(json.dumps(temp).encode()).hexdigest() if temp else "")


def main() -> int:
    if "--once" in sys.argv:
        if apply_once():
            return 0
        # Rules for the scope failed but deny-all may have worked: start only if it did.
        check = subprocess.run(["iptables", "-S", "OUTPUT"], capture_output=True, text=True)
        return 0 if "-P OUTPUT DROP" in check.stdout else 1
    if scopelib.LAYER2:
        threading.Thread(target=neighbour_keeper, daemon=True).start()
    last_hash, last_apply = file_hash(), time.monotonic()
    last_nb = ""
    while True:
        time.sleep(RECHECK_SECONDS)
        h = file_hash()
        try:
            nb_digest = neighbour_digest(scopelib.load())
        except Exception:
            nb_digest = last_nb
        if nb_digest != last_nb:
            last_nb, h = nb_digest, h + "|nb"  # force a re-apply
        if h != last_hash or time.monotonic() - last_apply > RESOLVE_EVERY_SECONDS:
            try:
                apply_once()
            except Exception as e:  # keep the last good rules; report the problem
                try:
                    write_status({"allowed": [], "excluded": [], "expired": [], "dns_servers": [], "warnings": [],
                                  "errors": [f"re-applying the scope failed, previous rules kept: {e}"]})
                except OSError:
                    pass
            last_hash, last_apply = h.removesuffix("|nb"), time.monotonic()


if __name__ == "__main__":
    sys.exit(main())
