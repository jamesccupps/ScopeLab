#!/usr/bin/env python3
"""Listen to the LAN and list the devices that announce themselves. Sends nothing.

usage: passive-discover.py <seconds> <interface>=<output pcap> [<interface>=<output pcap> ...]
(an empty interface means the one with the default route; all interfaces listen at the same time)
ARP, DHCP (hostnames, vendor classes), mDNS/Bonjour (names, services), SSDP/UPnP (servers, description URLs),
NetBIOS and LLMNR names; vendors from the MAC address prefix.
"""

import collections
import subprocess
import sys


def default_iface() -> str:
    out = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True).stdout.split()
    return out[out.index("dev") + 1] if "dev" in out else "eth0"


def vendors() -> dict:
    table = {}
    try:
        for line in open("/usr/share/nmap/nmap-mac-prefixes", encoding="utf-8", errors="replace"):
            if len(line) > 7 and not line.startswith("#"):
                table[line[:6].upper()] = line[7:].strip()
    except OSError:
        pass
    return table


def fields(pcap: str, filt: str, names: list[str]) -> list[list[str]]:
    argv = ["tshark", "-r", pcap, "-Y", filt, "-T", "fields", "-E", "separator=\t", "-E", "occurrence=a", "-E", "aggregator=,"]
    for n in names:
        argv += ["-e", n]
    out = subprocess.run(argv, capture_output=True, text=True).stdout
    return [l.split("\t") for l in out.splitlines() if l.strip()]


def main() -> int:
    seconds = int(sys.argv[1])
    pairs = []
    for arg in sys.argv[2:]:
        iface, pcap = arg.split("=", 1)
        pairs.append((iface or default_iface(), pcap))
    present = subprocess.run(["ip", "-o", "link", "show"], capture_output=True, text=True).stdout
    missing = [i for i, _ in pairs if f": {i}:" not in present and f": {i}@" not in present]
    pairs = [(i, pc) for i, pc in pairs if i not in missing]
    for i in missing:
        print(f"(interface {i} is not on this machine: skipped)")
    print(f"Listening on {', '.join(i for i, _ in pairs)} for {seconds} s (sending nothing)...", flush=True)
    procs = [subprocess.Popen(["timeout", str(seconds), "tcpdump", "-q", "-i", i, "-U", "-w", pc,
                               "broadcast or multicast or arp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for i, pc in pairs]
    for pr in procs:
        pr.wait()
    for i, pc in pairs:
        report(i, pc)
    print("\nNothing was sent. To test a device, add it on the Targets page first.")
    return 0


def report(iface: str, pcap: str) -> None:
    dev = collections.defaultdict(lambda: {"macs": set(), "names": set(), "services": set(), "seen": set()})
    mac_of_ip = {}

    for mac, ip in [(r[0], r[1]) for r in fields(pcap, "arp", ["arp.src.hw_mac", "arp.src.proto_ipv4"]) if len(r) > 1]:
        if ip and ip != "0.0.0.0":
            dev[ip]["macs"].add(mac); dev[ip]["seen"].add("ARP"); mac_of_ip[ip] = mac
    for r in fields(pcap, "dhcp", ["dhcp.hw.mac_addr", "dhcp.option.hostname", "dhcp.option.vendor_class_id",
                                    "dhcp.option.requested_ip_address", "ip.src"]):
        r += [""] * (5 - len(r))
        ip = r[3] or (r[4] if r[4] != "0.0.0.0" else "") or f"(mac {r[0]})"
        dev[ip]["macs"].add(r[0]); dev[ip]["seen"].add("DHCP")
        if r[1]: dev[ip]["names"].add(r[1])
        if r[2]: dev[ip]["services"].add(f"DHCP vendor: {r[2]}")
    # Every mDNS packet shows the sender is there; names and services only from answers (a query's "known answers"
    # list other devices' services, which would otherwise be credited to whoever asked).
    for r in fields(pcap, "mdns", ["ip.src", "eth.src", "ipv6.src"]):
        r += [""] * (3 - len(r))
        dev[r[0] or r[2]]["macs"].add(r[1]); dev[r[0] or r[2]]["seen"].add("mDNS")
    for r in fields(pcap, "mdns && dns.flags.response == 1", ["ip.src", "eth.src", "dns.resp.name", "dns.ptr.domain_name", "dns.srv.target", "dns.txt", "ipv6.src"]):
        r += [""] * (7 - len(r))
        ip = r[0] or r[6]
        dev[ip]["macs"].add(r[1]); dev[ip]["seen"].add("mDNS")
        for n in (r[2] + "," + r[4]).split(","):
            if n.endswith(".local") and not n.startswith("_"):
                dev[ip]["names"].add(n)
        for p in r[3].split(","):
            if "._tcp" in p or "._udp" in p:
                dev[ip]["services"].add("mDNS: " + p.split(".local")[0])
    for r in fields(pcap, "ssdp", ["ip.src", "eth.src", "http.server", "http.location", "http.request.line", "ipv6.src"]):
        r += [""] * (6 - len(r))
        ip = r[0] or r[5]
        dev[ip]["macs"].add(r[1]); dev[ip]["seen"].add("SSDP")
        if r[2]: dev[ip]["services"].add("UPnP server: " + r[2])
        if r[3]: dev[ip]["services"].add("UPnP description: " + r[3])
    for r in fields(pcap, "nbns or llmnr", ["ip.src", "eth.src", "nbns.name", "dns.qry.name", "ipv6.src"]):
        r += [""] * (5 - len(r))
        ip = r[0] or r[4]
        dev[ip]["macs"].add(r[1]); dev[ip]["seen"].add("NetBIOS/LLMNR")
        for n in (r[2] + "," + r[3]).split(","):
            n = n.split("<")[0].strip()
            if n and n not in ("WORKGROUP", "*"):
                dev[ip]["names"].add(n)

    # Fold IPv6-only sightings into the IPv4 entry of the same device (same MAC).
    def is_v4(k: str) -> bool:
        return k.count(".") == 3 and k.replace(".", "").isdigit()
    v4_by_mac = {m: ip for ip, d in dev.items() if is_v4(ip) for m in d["macs"] if m}
    for ip in [k for k in dev if not is_v4(k)]:
        target = next((v4_by_mac[m] for m in dev[ip]["macs"] if m in v4_by_mac), None)
        if target:
            for f in ("names", "services", "seen"):
                dev[target][f] |= dev[ip][f]
            del dev[ip]
    own = subprocess.run(["ip", "-4", "-o", "addr", "show", iface], capture_output=True, text=True).stdout.split()
    own_ip = own[own.index("inet") + 1].split("/")[0] if "inet" in own else ""

    vt = vendors()
    rows = []
    for ip, d in dev.items():
        macs = {m for m in d["macs"] if m}
        vend = {vt.get(m.replace(":", "").upper()[:6], "") for m in macs} - {""}
        names = sorted(d["names"]) + (["(this worker)"] if ip == own_ip else [])
        rows.append((ip or "?", ", ".join(sorted(macs)), ", ".join(sorted(vend)) or "?", ", ".join(names),
                     ", ".join(sorted(d["seen"])), sorted(d["services"])))
    def key(r):
        try:
            return tuple(int(x) for x in r[0].split("."))
        except ValueError:
            return (999,)
    rows.sort(key=key)
    net = subprocess.run(["ip", "-4", "-o", "route", "show", "dev", iface, "proto", "kernel"], capture_output=True, text=True).stdout.split()
    heard = ", ".join(sorted({x for r in rows for x in r[4].split(", ") if x})) or "nothing"
    print(f"\n=== {iface} ({net[0] if net else 'no address'}): {len(rows)} devices heard ({heard})\n")
    for ip, macs, vend, names, seen, services in rows:
        print(f"{ip:<16} {macs:<18} {vend[:40]:<40} {names}")
        print(f"{'':16} heard via: {seen}")
        for s in services[:8]:
            print(f"{'':16} {s}")


if __name__ == "__main__":
    sys.exit(main())
