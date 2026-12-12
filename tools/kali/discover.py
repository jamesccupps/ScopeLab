#!/usr/bin/env python3
"""Ask the network which devices are there, the way phone apps do: discovery queries to broadcast and multicast
addresses on the usual discovery ports, then list who answered. Read-only questions; every device on that network
hears them. Runs as the tools' user on the LAN worker (the firewall lets only discovery ports out to these
addresses). Every query is sent from the chosen network's own address (multicast would otherwise leave by the
main LAN), with a TTL of 1 so it stays on that network.

usage: discover.py SECONDS IFACE [IFACE ...]
  - TP-Link Kasa: {"system":{"get_sysinfo":{}}} to the network's broadcast address, UDP 9999
  - UPnP/SSDP: M-SEARCH ssdp:all to 239.255.255.250:1900
  - mDNS/Bonjour: which services are announced (_services._dns-sd._udp.local), then each service's devices
  - WS-Discovery: Probe to 239.255.255.250:3702 (printers, cameras, Windows machines)
"""

import json
import re
import socket
import struct
import subprocess
import sys
import time
import uuid


def iface_v4(iface: str) -> tuple[str, str]:
    out = subprocess.run(["ip", "-o", "-4", "addr", "show", "dev", iface], capture_output=True, text=True).stdout.split()
    addr = out[out.index("inet") + 1].split("/")[0] if "inet" in out else ""
    brd = out[out.index("brd") + 1] if "brd" in out else ""
    return addr, brd


def sock_for(addr: str, broadcast: bool = False) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((addr, 0))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
    if broadcast:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.3)
    return s


def collect(s: socket.socket, seconds: float) -> list[tuple[str, bytes]]:
    got, end = [], time.time() + seconds
    while time.time() < end:
        try:
            data, (ip, _) = s.recvfrom(65535)
            got.append((ip, data))
        except socket.timeout:
            continue
        except OSError:
            break
    return got


# --- TP-Link Kasa ----------------------------------------------------------------------------------------

def kasa(data: bytes, encrypt: bool) -> bytes:
    key, out = 171, bytearray()
    for b in data:
        if encrypt:
            key = key ^ b
            out.append(key)
        else:
            out.append(key ^ b)
            key = b
    return bytes(out)


def kasa_discover(iface: str, addr: str, brd: str, seconds: float) -> None:
    s = sock_for(addr, broadcast=True)
    s.sendto(kasa(json.dumps({"system": {"get_sysinfo": {}}}).encode(), True), (brd, 9999))
    seen = {}
    for ip, data in collect(s, seconds):
        try:
            seen[ip] = json.loads(kasa(data, False))["system"]["get_sysinfo"]
        except (ValueError, KeyError, TypeError):
            seen[ip] = {"raw": data[:60].hex()}
    print(f"[{iface}] TP-Link Kasa (UDP 9999 to {brd}): {len(seen)} answered")
    for ip, i in sorted(seen.items(), key=lambda kv: socket.inet_aton(kv[0])):
        print(f"  {ip:16} {i.get('alias', '?')!r} model={i.get('model', '?')} mac={i.get('mac') or i.get('mic_mac', '?')} "
              f"sw={i.get('sw_ver', '?')} hw={i.get('hw_ver', '?')}")


# --- UPnP / SSDP -----------------------------------------------------------------------------------------

def ssdp_discover(iface: str, addr: str, seconds: float) -> None:
    s = sock_for(addr)
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
           "ST: ssdp:all\r\n\r\n").encode()
    s.sendto(msg, ("239.255.255.250", 1900))
    by_ip: dict[str, dict] = {}
    for ip, data in collect(s, seconds):
        h = {}
        for line in data.decode("utf-8", "replace").split("\r\n")[1:]:
            k, _, v = line.partition(":")
            if v:
                h[k.strip().upper()] = v.strip()
        e = by_ip.setdefault(ip, {"server": set(), "st": set(), "location": set()})
        for k, key in (("SERVER", "server"), ("ST", "st"), ("LOCATION", "location")):
            if h.get(k):
                e[key].add(h[k])
    print(f"[{iface}] UPnP/SSDP (239.255.255.250:1900): {len(by_ip)} answered")
    for ip, e in sorted(by_ip.items(), key=lambda kv: socket.inet_aton(kv[0])):
        st = sorted(x for x in e["st"] if not x.startswith("uuid:"))
        print(f"  {ip:16} {' | '.join(sorted(e['server'])) or '?'}")
        if st:
            print(f"  {'':16} types: {', '.join(st[:6])}{' ...' if len(st) > 6 else ''}")
        if e["location"]:
            print(f"  {'':16} description: {sorted(e['location'])[0]}")


# --- mDNS / Bonjour --------------------------------------------------------------------------------------

def dns_name(data: bytes, i: int) -> tuple[str, int]:
    labels, jumped, end = [], False, i
    for _ in range(128):
        n = data[i]
        if n == 0:
            i += 1
            break
        if n & 0xC0 == 0xC0:
            if not jumped:
                end = i + 2
            i, jumped = ((n & 0x3F) << 8) | data[i + 1], True
            continue
        labels.append(data[i + 1:i + 1 + n].decode("utf-8", "replace"))
        i += 1 + n
    return ".".join(labels), (end if jumped else i)


def dns_query(names: list[str]) -> bytes:
    q = struct.pack(">HHHHHH", 0, 0, len(names), 0, 0, 0)
    for n in names:
        q += b"".join(bytes([len(p)]) + p.encode() for p in n.split(".")) + b"\0" + struct.pack(">HH", 12, 1)
    return q


def dns_records(data: bytes) -> list[tuple[str, int, object]]:
    try:
        qd, an, ns, ar = struct.unpack(">HHHH", data[4:12])
        i = 12
        for _ in range(qd):
            _, i = dns_name(data, i)
            i += 4
        out = []
        for _ in range(an + ns + ar):
            name, i = dns_name(data, i)
            rtype, _, _, rdlen = struct.unpack(">HHIH", data[i:i + 10])
            i += 10
            rd = data[i:i + rdlen]
            if rtype == 12:
                out.append((name, 12, dns_name(data, i)[0]))
            elif rtype == 33:
                out.append((name, 33, (struct.unpack(">H", rd[4:6])[0], dns_name(data, i + 6)[0])))
            elif rtype == 16:
                txt, j = [], 0
                while j < len(rd):
                    txt.append(rd[j + 1:j + 1 + rd[j]].decode("utf-8", "replace"))
                    j += 1 + rd[j]
                out.append((name, 16, txt))
            elif rtype == 1 and rdlen == 4:
                out.append((name, 1, socket.inet_ntoa(rd)))
            i += rdlen
        return out
    except (IndexError, struct.error):
        return []


def mdns_discover(iface: str, addr: str, seconds: float) -> None:
    s = sock_for(addr)
    s.sendto(dns_query(["_services._dns-sd._udp.local"]), ("224.0.0.251", 5353))
    types: set[str] = set()
    for _, data in collect(s, seconds / 2):
        types |= {str(v) for n, t, v in dns_records(data) if t == 12 and n == "_services._dns-sd._udp.local"}
    devices: dict[str, dict] = {}
    if types:
        s.sendto(dns_query(sorted(types)[:40]), ("224.0.0.251", 5353))
        for ip, data in collect(s, seconds / 2):
            d = devices.setdefault(ip, {"instances": set(), "txt": set()})
            for n, t, v in dns_records(data):
                if t == 12 and n in types:
                    d["instances"].add(f"{v}")
                elif t == 33:
                    d["instances"].add(f"{n} (port {v[0]})")
                elif t == 16:
                    d["txt"] |= {x for x in v if x.split("=", 1)[0].lower() in ("md", "model", "fn", "ty", "manufacturer", "rpmd", "am")}
    print(f"[{iface}] mDNS/Bonjour (224.0.0.251:5353): {len(types)} service types, {len(devices)} devices answered")
    if types:
        print(f"  services: {', '.join(sorted(types))}")
    for ip, d in sorted(devices.items(), key=lambda kv: socket.inet_aton(kv[0])):
        names = sorted({x.split(" (port")[0] for x in d["instances"]})
        print(f"  {ip:16} {'; '.join(names[:4])}{' ...' if len(names) > 4 else ''}")
        if d["txt"]:
            print(f"  {'':16} {', '.join(sorted(d['txt'])[:6])}")


# --- WS-Discovery ----------------------------------------------------------------------------------------

def wsd_discover(iface: str, addr: str, seconds: float) -> None:
    s = sock_for(addr)
    probe = ('<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://www.w3.org/2003/05/soap-envelope" '
             'xmlns:wsa="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:wsd="http://schemas.xmlsoap.org/ws/2005/04/discovery">'
             '<soap:Header><wsa:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</wsa:To>'
             '<wsa:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</wsa:Action>'
             f'<wsa:MessageID>urn:uuid:{uuid.uuid4()}</wsa:MessageID></soap:Header><soap:Body><wsd:Probe/></soap:Body></soap:Envelope>')
    s.sendto(probe.encode(), ("239.255.255.250", 3702))
    by_ip: dict[str, tuple[str, str]] = {}
    for ip, data in collect(s, seconds):
        text = data.decode("utf-8", "replace")
        types = re.search(r"<[\w:]*Types>([^<]*)<", text)
        xaddrs = re.search(r"<[\w:]*XAddrs>([^<]*)<", text)
        by_ip[ip] = ((types.group(1).strip() if types else "?"), (xaddrs.group(1).strip() if xaddrs else ""))
    print(f"[{iface}] WS-Discovery (239.255.255.250:3702): {len(by_ip)} answered")
    for ip, (types, xaddrs) in sorted(by_ip.items(), key=lambda kv: socket.inet_aton(kv[0])):
        print(f"  {ip:16} {types}{'  ' + xaddrs if xaddrs else ''}")


def main() -> int:
    seconds = max(3, min(int(sys.argv[1]), 60))
    for iface in sys.argv[2:]:
        addr, brd = iface_v4(iface)
        if not addr:
            print(f"[{iface}] has no IPv4 address: skipped\n")
            continue
        for name, run in (("Kasa", lambda: kasa_discover(iface, addr, brd, min(seconds, 5)) if brd else print(f"[{iface}] no broadcast address")),
                          ("SSDP", lambda: ssdp_discover(iface, addr, min(seconds, 6))),
                          ("mDNS", lambda: mdns_discover(iface, addr, seconds)),
                          ("WSD", lambda: wsd_discover(iface, addr, min(seconds, 4)))):
            try:
                run()
            except OSError as e:
                print(f"[{iface}] {name} query failed: {e}")
            sys.stdout.flush()
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
