# The LAN worker VM

The Kali container on your computer sits behind Docker's network translation. That's fine for scanning TCP services
and for offline work, but it can't see your network at layer 2: no ARP, unreliable UDP, no broadcast discovery, and
devices can't connect back to it. The **LAN worker** fixes that. It's a small Linux VM with its own address on your
network, running the same Kali tools with the same scope check, firewall and audit log. In chats it's the
**Kali (LAN)** chip.

Windows only for now (Hyper-V). Needs Windows 10/11 Pro, Enterprise or Education.

## How it's set up

- Its **lan** adapter is on a Hyper-V switch **bridged** to one of your computer's network adapters, so it gets its
  own address from your router (DHCP). Your computer keeps its own address; Windows just moves its connection onto
  "vEthernet (scopelab-lan)" with the same settings.
- Optionally, an **iot** adapter on a second VLAN (for example an IoT network), if your computer's switch port
  carries that VLAN tagged. It gets an address there, but no default route or DNS from it.
- It's managed only over a private **host-only link** (your computer 10.251.0.1, the worker 10.251.0.10). Its SSH and
  its tool server listen only there; nothing listens on your network's side.
- Its firewall covers the **whole VM**: no internet; only DHCP, DNS and the scope. It never routes between the
  networks it's on (forwarding is off).
- No MAC spoofing: it can't pretend to be another device.
- The console pushes the scope to it every few seconds and copies finished results back to
  `workspace\evidence\<project>\worker-lan\`.

## Setting it up

Tick **LAN worker VM** in the installer and pick the adapter to bridge (the wired one your computer uses is best;
Wi-Fi works for most tests, but most Wi-Fi drivers can't bridge properly, so layer-2 tricks behave differently).
Or later, in an administrator PowerShell in the ScopeLab folder:

```powershell
.\vms\worker\setup.ps1 -Adapter "Ethernet"            # add -IotVlan 3 for a second VLAN
```

**Your connection drops for a few seconds** while Windows moves it onto the bridged switch. It takes about 15
minutes: keys (and the VM's host key, so your computer knows its identity from the start), the Ubuntu image (checked
against Ubuntu's SHA-256 list), the switches, the VM, Docker inside it, then a copy of the Kali tools (about 3 GB),
and finally the worker's address in `.env` and a console restart. Files: `vm-disks\worker`; log: `setup.log` there.

## Using it

Turn on the **Kali (LAN)** chip. Things only the worker can do:

- `passive_discover`: listen for devices announcing themselves (needs no scope; sends nothing).
- `discover`: send the usual read-only discovery queries (SSDP/UPnP, mDNS, WS-Discovery, Kasa) and list who answers.
- UDP scans, ARP, multicast, and anything a device must connect back to (a callback, a fake update server).
- Targets by **MAC address** ([targets](targets-and-scope.md#by-mac-address-lan-worker)).
- The **relay**: watch a device talk to its cloud. Approve a relay request (the device and the server), point the
  device at the worker (often its cloud-server setting), and the relay carries only that device's connections to that
  one server, saving both directions. TLS stays encrypted; you see who it talks to, when and how much.

## After a Kali update

When the lab is updated, the PC's Kali image is rebuilt; **Update ScopeLab** copies it to the worker by itself. By
hand: `.\vms\worker\update.ps1`.

## Removing it

`.\vms\worker\remove.ps1` (administrator) deletes the VM, its disk and both switches, gives your network adapter back
to Windows directly (the connection drops for a few seconds) and takes the worker out of `.env`.
