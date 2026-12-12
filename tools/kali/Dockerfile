# ScopeLab Kali tools container. Built locally from Kali's official image (Docker Hub kalilinux/kali-rolling).
# Rebuild to update the tools, templates and Exploit-DB (the running container has no internet):
#   docker compose build --pull kali
FROM docker.io/kalilinux/kali-rolling:latest

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates python3 python3-venv python3-yaml sudo iptables iproute2 libcap2-bin procps \
      util-linux curl dnsutils netcat-openbsd \
      nmap ncat whatweb nikto nuclei ffuf gobuster sqlmap sslscan testssl.sh hydra john \
      smbclient enum4linux-ng snmp exploitdb dirb wordlists \
      tshark tcpdump binwalk radare2 yara binutils file xxd \
      unblob sasquatch squashfs-tools python3-jefferson cramfsswap mtd-utils 7zip cpio lzop lz4 zstd xz-utils \
      unzip unar lzip arj u-boot-tools device-tree-compiler srecord gdb-multiarch \
      telnet openssh-client sshpass tftp-hpa wget socat mosquitto-clients libcoap3-bin \
 && rm -rf /var/lib/apt/lists/*

# 'mcp' runs the tool server; 'runner' runs the tools and can do nothing else (no sudo of its own).
# 'relay' runs only the relay (relay-launch, LAN worker): the firewall lets it alone reach an upstream server the
# user approved; mcp may start it through relay-launch and stop it with kill, nothing else.
RUN useradd --system --no-create-home --shell /usr/sbin/nologin mcp \
 && useradd --create-home --shell /bin/bash runner \
 && useradd --system --no-create-home --shell /usr/sbin/nologin relay \
 && printf '%s\n' \
      'Defaults:mcp !use_pty, !requiretty, !lecture, !syslog, !pam_session, env_reset' \
      'mcp ALL=(runner) NOPASSWD: ALL' \
      'mcp ALL=(root) NOPASSWD: /opt/seclab/relay-launch' \
      'mcp ALL=(relay) NOPASSWD: /usr/bin/kill' > /etc/sudoers.d/seclab \
 && chmod 440 /etc/sudoers.d/seclab \
 && visudo -c \
 && setcap cap_net_raw,cap_net_bind_service+eip "$(readlink -f "$(command -v nmap)")" \
 && setcap cap_net_raw,cap_net_admin+eip "$(readlink -f "$(command -v tcpdump)")"

RUN python3 -m venv /opt/seclab/venv \
 && /opt/seclab/venv/bin/pip install --no-cache-dir mcp==2.3.0 pyyaml==6.0.4

# Nuclei templates, downloaded now because the running container cannot reach GitHub.
RUN su runner -s /bin/sh -c 'nuclei -update-templates' >/dev/null 2>&1; \
    test -d /home/runner/.local/nuclei-templates && echo "nuclei templates installed" || echo "nuclei templates NOT downloaded"

# Build context is tools/ (the scope check is shared with the console).
COPY common/scope.py kali/firewall.py kali/server.py kali/entrypoint.sh kali/fw-triage.sh kali/device-shell.py kali/passive-discover.py kali/relay.py kali/relay-launch kali/discover.py /opt/seclab/
RUN sed -i 's/\r$//' /opt/seclab/*.py /opt/seclab/*.sh /opt/seclab/relay-launch \
 && chmod 755 /opt/seclab/entrypoint.sh /opt/seclab/fw-triage.sh /opt/seclab/device-shell.py /opt/seclab/passive-discover.py /opt/seclab/discover.py \
 && chown root:root /opt/seclab/relay-launch /opt/seclab/relay.py && chmod 755 /opt/seclab/relay-launch && chmod 644 /opt/seclab/relay.py

EXPOSE 8101
ENTRYPOINT ["/opt/seclab/entrypoint.sh"]
