#!/bin/sh
# ScopeLab agents container start: lock the network down, start the egress proxy, then run the agent runner as an
# unprivileged user. After this script nothing runs as root and nothing can change the firewall.
#   out to the internet: only the egress user, only port 443 (and the proxy allows only model API hosts)
#   out to the lab: the lab's tool servers (ports 8101-8106 on this Docker network) and the LAN worker's (8101)
#   everything else: rejected. The agents' own shells can't reach targets: only the lab's tools can.
set -eu
mkdir -p /var/log/agents /workspace/work
chmod 1777 /var/log/agents
chown -R agent:agent /home/agent

python3 - <<'PY'
import ipaddress, os, re, subprocess, sys
subnet = subprocess.run(["ip", "-o", "-4", "addr", "show", "eth0"], capture_output=True, text=True).stdout.split()
subnet = str(ipaddress.ip_interface(subnet[subnet.index("inet") + 1]).network) if "inet" in subnet else ""
text = open("/etc/resolv.conf").read()
dns = []
m = re.search(r"ExtServers:\s*\[([^\]]*)\]", text)
for part in re.split(r"[\s,]+", m.group(1) if m else ""):
    part = re.sub(r"^host\((.*)\)$", r"\1", part.strip())
    try:
        if ipaddress.ip_address(part).version == 4:
            dns.append(part)
    except ValueError:
        pass
worker = os.environ.get("SCOPELAB_LAN_WORKER", "").strip()  # the LAN worker VM, if this lab has one
rules = ["*filter", ":INPUT ACCEPT [0:0]", ":FORWARD DROP [0:0]", ":OUTPUT DROP [0:0]",
         "-A OUTPUT -o lo -j ACCEPT",
         "-A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT",
         "-A OUTPUT -m owner --uid-owner egress -p tcp --dport 443 -j ACCEPT"]
for d in dns:  # Docker's resolver forwards from inside this container
    rules += [f"-A OUTPUT -d {d} -p udp --dport 53 -j ACCEPT", f"-A OUTPUT -d {d} -p tcp --dport 53 -j ACCEPT"]
if subnet:
    rules.append(f"-A OUTPUT -d {subnet} -p tcp --dport 8101:8106 -j ACCEPT")
if worker:
    rules.append(f"-A OUTPUT -d {worker} -p tcp --dport 8101 -j ACCEPT")
rules += ["-A OUTPUT -p tcp -j REJECT --reject-with tcp-reset", "-A OUTPUT -j REJECT", "COMMIT", ""]
r = subprocess.run(["iptables-restore"], input="\n".join(rules), text=True, capture_output=True)
if r.returncode:
    print("firewall failed:", r.stderr, file=sys.stderr)
    sys.exit(1)
subprocess.run(["ip6tables-restore"], input="*filter\n:INPUT ACCEPT [0:0]\n:FORWARD DROP [0:0]\n:OUTPUT DROP [0:0]\n"
               "-A OUTPUT -o lo -j ACCEPT\nCOMMIT\n", text=True, capture_output=True)
print(f"agents firewall: lab tools on {subnet}" + (f" and {worker}" if worker else "") + f", DNS {dns}, internet only through the proxy")
PY

setpriv --reuid=egress --regid=egress --init-groups --inh-caps=-all --bounding-set=-all python3 /opt/agents/egress_proxy.py &
exec setpriv --reuid=agent --regid=agent --init-groups --inh-caps=-all --bounding-set=-all env HOME=/home/agent python3 /opt/agents/agentd.py
