# Targets and scope

The scope is the list of devices and networks the lab's tools may touch. It's the most important safety part of
ScopeLab: anything not on it is **refused** by the tool server before a command runs, and **blocked** by the Kali
containers' firewall even if a command tries anyway.

![The Targets page](images/targets.png)

Only add systems **you own or have written permission to test**. Only you add targets: models can't edit the scope.

## Adding a target

**Targets** page > add:

- an **address**: `192.168.1.50`
- a **network**: `192.168.1.0/24` (every address in it)
- a **host name**: `nas.home.arpa` (what it resolves to)
- (with the [LAN worker](lan-worker.md)) a **MAC address**: the device wherever it is, by its hardware address

Add a **note** (who it belongs to, why) and optionally an **end date**: after that day it's out of scope by itself.
Tick that it's yours or you're authorized, and save. The firewall picks it up within a few seconds.

### Excluding

**Exclude** an address inside a network you've added (your router, a printer you don't want touched): it's never
touched, whatever else the scope says.

### By MAC address (LAN worker)

The LAN worker hears the network at layer 2, so it can follow devices by their hardware address:

- **A MAC alone** is in scope wherever that device is. Its current address comes from what the worker hears, and the
  worker's kernel sends that address's packets only to that MAC, so a reused address can't reach another device.
- **An address pinned to a MAC**: the address is in scope only while that device has it.
- **An excluded MAC** is never touched, whatever address it has (on the PC's Kali too).
- The devices' **IPv6** addresses, learned from their traffic, come with them.

## What "in scope" allows

The scope decides **who** gets touched. On a device in scope, any port, protocol or technique is fair game, with
one rule models follow: they **ask you before anything disruptive** (changing or deleting data, locking accounts,
taking a service down, touching building-automation or other fragile equipment).

No scope is needed for offline work: files you add, research, the workbench.

## When a model needs more: requests

Sometimes a step needs something that isn't a target. Models never work around a refusal; they **ask**, and you get
an **Approve/Deny** card on every console page. Approved requests end by themselves (5 minutes to 8 hours), and the
Targets page's **Temporary** list shows them, ends them early, or adds one by hand.

| Kind | What it allows |
| --- | --- |
| **target** | Another device or host, in scope for a while (only one you own or may test) |
| **name** | A host name or address that only appears in a command as text and is never contacted: e.g. a vendor's cloud server written back into a device's settings, an NTP server |
| **relay** (LAN worker) | The device's own connections to one server (its cloud) are carried through a relay that saves what passes, so you can watch it talk. Only the relay reaches that server |
| **client** | Plain HTTPS requests to a vendor's API with your own account there (secrets saved under Models & keys > Vendor accounts; the model never sees them) |

Someone else's servers (a vendor's cloud, public services) are never targets.

## Discovery

On the LAN worker, `passive_discover` only listens (sends nothing, needs no scope) and `discover` sends the usual
read-only discovery queries a phone app sends (SSDP/UPnP, mDNS, WS-Discovery, Kasa) to everyone on a network and
lists who answers. Neither touches a device beyond that.

## The file behind it

The Targets page writes `scope/scope.yaml` in the ScopeLab folder. You can edit it by hand too (the format is in
`install/scope.example.yaml`); the tools pick up changes within a few seconds. The console shows the scope the tools
actually use, with any errors in the file.

## How it's enforced

See [how the safety parts work](safety.md): the scope check, the firewall rules, the audit log.
