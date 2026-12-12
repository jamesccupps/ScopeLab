#!/usr/bin/env python3
"""Run commands on a device over telnet or SSH and print what each one returned.

usage: device-shell.py <telnet|ssh> <host> <port>    with JSON on stdin: {"user", "password", "commands", "timeout"}
Credentials come on stdin, so they never appear in the process list or the audit log.
"""

import json
import os
import re
import select
import socket
import subprocess
import sys
import time

IAC, DONT, DO, WONT, WILL, SB, SE = 255, 254, 253, 252, 251, 250, 240
PROMPT = re.compile(rb"([#$>%]|\]\s?)\s*$")


def telnet(host: str, port: int, user: str, password: str, commands: list[str], timeout: float) -> int:
    s = socket.create_connection((host, port), timeout=10)
    s.setblocking(False)

    def read(idle: float = 1.2, total: float = 8.0) -> bytes:
        buf, end, last = b"", time.time() + total, time.time()
        while time.time() < end:
            r, _, _ = select.select([s], [], [], 0.2)
            if r:
                try:
                    chunk = s.recv(65536)
                except BlockingIOError:
                    continue
                if not chunk:
                    break
                buf += chunk
                last = time.time()
            elif buf and time.time() - last > idle:
                break
        return negotiate(buf)

    def negotiate(data: bytes) -> bytes:
        out, i = bytearray(), 0
        while i < len(data):
            b = data[i]
            if b == IAC and i + 1 < len(data):
                cmd = data[i + 1]
                if cmd in (DO, DONT, WILL, WONT) and i + 2 < len(data):
                    opt = data[i + 2]
                    s.sendall(bytes([IAC, WONT if cmd in (DO, DONT) else DONT, opt]))
                    i += 3
                    continue
                if cmd == SB:
                    j = data.find(bytes([IAC, SE]), i)
                    i = j + 2 if j != -1 else len(data)
                    continue
                i += 2
                continue
            out.append(b)
            i += 1
        return bytes(out)

    def send(line: str) -> None:
        s.sendall(line.encode() + b"\r\n")

    banner = read(idle=1.5, total=6)
    sys.stdout.write(banner.decode(errors="replace"))
    if re.search(rb"(login|username|user name)\s*:\s*$", banner.lower().strip() + b" ", re.I) or b"login:" in banner.lower():
        send(user)
        sys.stdout.write(read(idle=1.0, total=5).decode(errors="replace"))
        send(password)
        after = read(idle=1.5, total=8)
        sys.stdout.write(after.decode(errors="replace"))
        if re.search(rb"incorrect|failed|denied|invalid", after, re.I):
            print("\n### login failed")
            return 3
    for cmd in commands:
        print(f"\n### $ {cmd}")
        send(cmd)
        out = read(idle=2.0, total=timeout)
        text = out.decode(errors="replace")
        if text.startswith(cmd):
            text = text[len(cmd):].lstrip("\r\n")
        sys.stdout.write(text)
    send("exit")
    s.close()
    return 0


def ssh(host: str, port: int, user: str, password: str, commands: list[str], timeout: float) -> int:
    env = dict(os.environ, SSHPASS=password)
    code = 0
    for cmd in commands:
        print(f"\n### $ {cmd}")
        sys.stdout.flush()
        argv = ["sshpass", "-e", "ssh", "-p", str(port), "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR", "-o", "HostKeyAlgorithms=+ssh-rsa",
                "-o", "PubkeyAcceptedAlgorithms=+ssh-rsa", f"{user}@{host}", cmd]
        try:
            r = subprocess.run(argv, env=env, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            print("(timed out)")
            continue
        sys.stdout.write(r.stdout.decode(errors="replace"))
        if r.stderr:
            sys.stdout.write(r.stderr.decode(errors="replace"))
        code = code or r.returncode
        if r.returncode == 5:
            print("### login failed")
            return 3
    return code


def main() -> int:
    proto, host, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
    spec = json.loads(sys.stdin.read() or "{}")
    commands = [c for c in spec.get("commands", []) if c.strip()][:40]
    timeout = float(spec.get("timeout", 15))
    user, password = spec.get("user", ""), spec.get("password", "")
    if proto == "telnet":
        return telnet(host, port, user, password, commands, timeout)
    return ssh(host, port, user, password, commands, timeout)


if __name__ == "__main__":
    sys.exit(main())
