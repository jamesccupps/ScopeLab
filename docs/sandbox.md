# The sandbox VM

Some questions need a program to actually run: what does this binary do when it starts, what does it try to reach,
what files does it drop? The sandbox is an isolated Linux VM for exactly that. Models use it through the **Sandbox**
chip (`sandbox_run`), and you get back what the program did.

Windows only for now (Hyper-V). Needs Windows 10/11 Pro, Enterprise or Education.

## How it's isolated

- The VM sits on a **host-only switch** (`scopelab-sandbox`): only your computer (10.250.0.1) and the VM
  (10.250.0.10). No internet, no LAN.
- Inside, each sample runs as an **unprivileged user** in its own network namespace whose only neighbour is a
  **fake internet**: INetSim (fake web, mail, FTP and other services) and a fake DNS that answers every name with
  INetSim's address and logs the question.
- Everything is recorded: system calls (strace, per process), traffic (pcap), DNS questions, the fake services'
  log, files it created or changed (zipped with the password `infected`), its output, and what was still running at
  the end.
- A **clean checkpoint** is taken right after setup; reset to it any time.
- ARM and MIPS programs run through QEMU user mode; with `rootfs=` set to an unpacked firmware's root file system, the
  program uses its device's own libraries.

## Setting it up

Tick **Sandbox VM** in the installer, or later, in an administrator PowerShell in the ScopeLab folder:

```powershell
.\vms\sandbox\setup.ps1
```

It takes 10 to 20 minutes and:

1. makes the SSH key the console uses (`keys\sandbox_ed25519`) and the VM's own host key (so your computer knows the
   VM's identity before the first connection);
2. downloads Ubuntu 24.04's cloud image, checks its SHA-256 against Ubuntu's list, and converts it to a 60 GB
   dynamic disk (it starts at about 4 GB);
3. creates the host-only switch and the VM (2 processors, 1 to 4 GB of memory);
4. boots it once on Hyper-V's *Default Switch*, so it can install its tools from Ubuntu; it switches itself off
   when that's done;
5. moves it to the host-only switch for good, checks it answers there, and takes the clean checkpoint.

The VM's files go to `vm-disks\sandbox` in the ScopeLab folder (`-VmDir` to put them elsewhere). The log is
`vm-disks\sandbox\setup.log`. The console finds the sandbox by itself; restart the console if a chat doesn't offer the
Sandbox chip yet (`docker compose restart console`).

## Using it

Add the file on **Files & evidence** (it's hashed and saved, never run on your computer), then in a chat:

> Run the program I added in the sandbox for 60 seconds and tell me what it does.

Results are saved under `workspace\evidence\<project>\sandbox\<run>\` and summarized in the chat: programs started,
network attempts, DNS names, fake services contacted, files changed. Open `traffic.pcap` with `pcap_analyze`.

For firmware programs: unpack the firmware first (`firmware_extract`), then:

> Run the web server from that firmware in the sandbox with the firmware's root file system.

## Resetting and updating

- **Reset** to the clean checkpoint (anything a sample left behind is gone): `.\vms\sandbox\revert.ps1`
  (administrator).
- **Updating its tools** needs internet, which it normally doesn't have: in Hyper-V Manager, connect its network
  adapter to *Default Switch*, sign in through its console window and run `sudo apt update && sudo apt upgrade`, connect
  it back to `scopelab-sandbox`, then make that the new clean state with `.\vms\sandbox\refresh-clean.ps1`. Never with a
  sample inside.
- **Removing it**: `.\vms\sandbox\remove.ps1` (administrator) deletes the VM, its disk, its switch and its key.

## Good to know

- The sandbox is for observing behaviour, not a guarantee: a sample that detects the VM or the fake internet may
  behave differently, and anything that escapes a VM is beyond what this protects against. Don't run samples you
  suspect target Hyper-V.
- Windows samples need a Windows sandbox, which isn't included (it needs a Windows license).
