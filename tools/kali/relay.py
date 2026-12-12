"""ScopeLab relay: carry one in-scope device's own TCP connections to the upstream server the user approved, and save
everything that passes as evidence.

Runs on the LAN worker as the 'relay' user (started by relay-launch through the tool server's relay_start), whose
only privilege is listening on low ports like 443. The firewall lets the relay user, and nothing else in the lab,
reach the approved upstream host on its port; the relay itself accepts connections only from the device and stops
when the user's allowance ends. It passes bytes through unchanged (TLS stays encrypted); it records them.

usage: relay.py --device IP --upstream HOST --port N --listen IP:PORT --out DIR --seconds N
"""

from __future__ import annotations

import argparse
import asyncio
import datetime
import os
import sys
import time

sys.path.insert(0, "/opt/seclab")
import scope as scopelib  # noqa: E402

CAP = 32 * 1024 * 1024  # bytes saved per direction per connection; the rest is counted, not kept


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%H:%M:%S")


def say(line: str) -> None:
    print(f"[{now()}] {line}", flush=True)


def tls_server_name(data: bytes) -> str:
    """The server name (SNI) from a TLS ClientHello, if the first bytes are one."""
    try:
        if len(data) < 43 or data[0] != 0x16 or data[5] != 0x01:
            return ""
        i = 9 + 2 + 32  # record + handshake headers, version, random
        i += 1 + data[i]  # session id
        i += 2 + int.from_bytes(data[i:i + 2], "big")  # cipher suites
        i += 1 + data[i]  # compression methods
        end = i + 2 + int.from_bytes(data[i:i + 2], "big")
        i += 2
        while i + 4 <= min(end, len(data)):
            etype, elen = int.from_bytes(data[i:i + 2], "big"), int.from_bytes(data[i + 2:i + 4], "big")
            if etype == 0:  # server_name
                j = i + 4 + 2
                if data[j] == 0:
                    n = int.from_bytes(data[j + 1:j + 3], "big")
                    return data[j + 3:j + 3 + n].decode("ascii", "replace")
            i += 4 + elen
    except (IndexError, ValueError):
        pass
    return ""


class Relay:
    def __init__(self, a: argparse.Namespace):
        self.a = a
        self.n = 0
        self.stop_at = time.time() + a.seconds
        self.totals = {"connections": 0, "refused": 0, "to_server": 0, "to_device": 0}

    def allowed(self) -> dict | None:
        return scopelib.relay_for(self.a.device, self.a.upstream, self.a.port)

    async def pipe(self, r: asyncio.StreamReader, w: asyncio.StreamWriter, path: str, key: str, first: list) -> None:
        kept = 0
        with open(path, "wb") as f:
            try:
                while data := await r.read(65536):
                    if first is not None and not first:
                        first.append(data)
                        if sni := tls_server_name(data):
                            say(f"  TLS ClientHello, server name {sni}")
                    if kept < CAP:
                        f.write(data[:CAP - kept])
                        kept += min(len(data), CAP - kept)
                    self.totals[key] += len(data)
                    w.write(data)
                    await w.drain()
            except (ConnectionError, OSError):
                pass
            finally:
                try:
                    w.close()
                except Exception:
                    pass

    async def handle(self, dr: asyncio.StreamReader, dw: asyncio.StreamWriter) -> None:
        peer = (dw.get_extra_info("peername") or ("?",))[0]
        if peer != self.a.device:
            self.totals["refused"] += 1
            say(f"refused a connection from {peer}: the relay carries only {self.a.device}'s traffic")
            dw.close()
            return
        if not self.allowed():
            say(f"refused a connection from {peer}: the relay allowance has ended")
            dw.close()
            return
        self.n += 1
        n = self.n
        self.totals["connections"] += 1
        say(f"#{n} {peer} connected; opening {self.a.upstream}:{self.a.port}")
        try:
            ur, uw = await asyncio.wait_for(asyncio.open_connection(self.a.upstream, self.a.port), 15)
        except (OSError, asyncio.TimeoutError) as e:
            say(f"#{n} could not reach {self.a.upstream}:{self.a.port}: {e}")
            dw.close()
            return
        say(f"#{n} relaying {peer} <-> {uw.get_extra_info('peername')}")
        base = os.path.join(self.a.out, f"conn-{n:03d}")
        t0 = time.time()
        await asyncio.gather(
            self.pipe(dr, uw, base + "-device-to-server.bin", "to_server", []),
            self.pipe(ur, dw, base + "-server-to-device.bin", "to_device", None))
        say(f"#{n} closed after {time.time() - t0:.1f} s")

    async def run(self) -> int:
        if not self.allowed():
            say(f"Not started: no relay allowance in force for {self.a.device} -> {self.a.upstream}:{self.a.port}.")
            return 2
        host, _, port = self.a.listen.rpartition(":")
        server = await asyncio.start_server(self.handle, host, int(port))
        say(f"Relay listening on {self.a.listen} for {self.a.device} only, carrying its connections to "
            f"{self.a.upstream}:{self.a.port}. Saving to {self.a.out}. Ends by {datetime.datetime.fromtimestamp(self.stop_at, datetime.timezone.utc):%H:%M} UTC.")
        try:
            while time.time() < self.stop_at:
                await asyncio.sleep(5)
                if not self.allowed():
                    say("The relay allowance ended: stopping.")
                    break
        finally:
            server.close()
            say(f"Stopped. {self.totals['connections']} connection(s), {self.totals['to_server']:,} bytes device->server, "
                f"{self.totals['to_device']:,} bytes server->device, {self.totals['refused']} refused from other addresses.")
        return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", required=True)
    ap.add_argument("--upstream", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--listen", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=int, default=1800)
    a = ap.parse_args()
    a.upstream = a.upstream.lower().rstrip(".")
    os.makedirs(a.out, exist_ok=True)
    try:
        return asyncio.run(Relay(a).run())
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
