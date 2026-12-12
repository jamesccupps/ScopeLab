# Installing ScopeLab on Windows

The installer does everything: it gets WSL 2, Docker Desktop and Ollama if they're missing, builds the lab, downloads
a local model sized to your graphics card, adds shortcuts and opens the console. You click through one window.

## Before you start

- **Windows 10 (21H2 or newer) or Windows 11**, 64-bit.
- **Virtualization turned on** in the PC's firmware (BIOS/UEFI): "Intel VT-x" or "AMD SVM". Most PCs have it on;
  Task Manager > Performance > CPU shows "Virtualization: Enabled". The installer tells you if it's off.
- **16 GB of memory** or more (8 GB works if you use cloud models only).
- **About 30 GB of free disk**, plus the models you download (4 to 20 GB each) and the optional parts.
- **winget** (the "App Installer" from the Microsoft Store): Windows 11 and recent Windows 10 have it. The installer
  tells you if it's missing.
- For the optional **VMs** (sandbox, LAN worker): Windows 10/11 **Pro, Enterprise or Education** (Hyper-V). Home
  editions can use everything else.

You don't need to install anything else first.

## 1. Download and unzip

Download **[ScopeLab.zip](https://github.com/jamesccupps/ScopeLab/releases/latest/download/ScopeLab.zip)** and unzip
it to a simple place, for example `C:\ScopeLab` or `D:\ScopeLab`. The folder is where the lab lives from now on (your
evidence, reports and settings go there too), so pick a drive with room. Avoid network drives and paths with quotes
or unusual characters.

## 2. Run the installer

Double-click **Install ScopeLab** in that folder. Windows may warn that the file came from the internet: choose
**Run** (or *More info > Run anyway*). The installer clears that mark on its own files, so the Start, Stop and Update
shortcuts won't ask again.

It looks at your PC first, then shows this window:

![The installer's window](images/installer.png)

- **The lab itself** is always installed: the console, the Kali tools, the workbench and the search engine.
- **Local models with Ollama** (recommended): runs models on your PC. *Download now* offers three models picked for
  your graphics card: everyday, unrestricted and security-tuned ([what that means](models.md)). Choose one now, or
  *Nothing now* and pick later on the console's *Local models* page.
- **Coding agents**: Claude Code, Gemini CLI and Antigravity CLI in a locked container. You sign them in with your
  own accounts later ([agents](agents.md)).
- **Ghidra**: the decompiler, for reverse engineering programs and firmware (a 5.5 GB download).
- **LibreChat**: a second chat app with the same tools. The console's own chat does everything it does.
- **Sandbox VM** and **LAN worker VM** (Hyper-V): see [sandbox](sandbox.md) and [LAN worker](lan-worker.md) before
  ticking these. The LAN worker *bridges* the network adapter you pick: Windows moves your PC's connection onto a
  Hyper-V switch, and the connection drops for a few seconds once. *IoT VLAN* is only for networks where your PC's
  switch port carries a second VLAN; leave it empty otherwise.
- **Docker's terms**: if Docker Desktop isn't installed yet, tick that you accept its Subscription Service
  Agreement. Docker Desktop is free for personal use, education, non-commercial open source and small businesses
  (under 250 employees and under $10 million a year); larger companies need a paid Docker subscription.

Click **Install**. You can change your mind later: run the installer again and tick different boxes.

## 3. Let it work

The window shows each step. On a fresh Windows 11 PC with a fast connection, the whole install took about 20 minutes in our test,
with two restarts (WSL, then Docker). What happens, roughly in order:

| Step | Time | Notes |
| --- | --- | --- |
| WSL 2 | 2 to 5 min | Only if missing. **Windows asks for permission** (a UAC prompt), then needs **a restart**: the installer asks, and carries on by itself after you sign in again. |
| Docker Desktop | 5 to 10 min | Only if missing. Windows asks for permission. If Docker added you to its `docker-users` group, Windows needs you to sign out and back in once; the installer asks and carries on afterwards. |
| Ollama | 1 to 2 min | Only if missing and ticked. |
| Settings | seconds | Makes `.env` with new random secrets, the folders, an empty scope, and `.mcp.json` for Claude Code. |
| Downloads and build | 10 to 40 min | The Kali tools are the big part (about 3 GB). |
| Start | 1 min | Then the console answers at http://localhost:3090. |
| Model | 5 to 30 min | The one you picked (4 to 20 GB). |
| VMs | 10 to 20 min each | Only if ticked: each opens an administrator window. A failed VM doesn't stop the rest. |
| Shortcuts | seconds | Desktop: **ScopeLab**. Start menu: **ScopeLab** (start, stop, update, uninstall, guide). |

If anything stops it, the window says what and why, and the log is in `state\install.log`. Fix the problem and run
**Install ScopeLab** again: it keeps what's done and carries on.

## 4. Open the console

At the end, the console opens in your browser at **http://localhost:3090** (and the desktop shortcut **ScopeLab**
opens it any time). Choose a passphrase, then follow the **Get started** card: [Getting started](getting-started.md).

## Day to day

In the ScopeLab folder, and in the Start menu's **ScopeLab** folder:

- **Start ScopeLab**: starts Docker Desktop if needed, then the lab, and opens the console.
- **Stop ScopeLab**: stops the lab (your data stays). It asks first if a chat or scan is still working.
- **Update ScopeLab**: gets the newest release and rebuilds; keeps your settings, keys and data ([updating](updating.md)).
- **Uninstall ScopeLab**: removes it, and asks whether to delete your data too.

The lab also starts by itself when Docker Desktop starts (its containers restart unless you stopped them). Docker
Desktop can start with Windows: Docker Desktop > Settings > General > *Start Docker Desktop when you sign in*.

## Without the window

For scripted installs, `install\windows\install.ps1` takes the choices as parameters:

```powershell
powershell -ExecutionPolicy Bypass -File .\install\windows\install.ps1 -Parts agents,ghidra -Model gemma4-12b -AcceptDockerTerms
```

`-Parts` lists optional parts (`agents`, `ghidra`, `librechat`, `sandbox`, `worker`, `noollama`); `-Model` is a model
id from `tools\console\app\models.json` or `none`; `-Adapter` and `-IotVlan` go with `worker`. Add `-Unattended` for no
questions and no pauses: it restarts Windows by itself when WSL or Docker needs it (up to two restarts on a fresh PC)
and carries on after the next sign-in.

## Problems?

See [Troubleshooting](troubleshooting.md#installing). The most common: virtualization off in the firmware, a pending
Windows restart, or Docker Desktop waiting for you to finish its first-start screens (open it from the Start menu).
