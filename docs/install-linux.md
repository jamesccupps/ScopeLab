# Installing ScopeLab on Linux

One script installs Docker (if missing), sets up Ollama in a container with your graphics card, builds the lab,
downloads a model sized to your hardware and adds the `scopelab` command.

## Before you start

- **Ubuntu 22.04 or newer, or Debian 12 or newer** (the installer installs Docker from their packages). Other
  distributions work if Docker Engine with the compose plugin (2.20 or newer) is installed already.
- **64-bit x86** (the Kali image is amd64), with **16 GB of memory** (8 GB for cloud models only) and **about 30 GB
  of free disk** plus models.
- **python3**, **curl** and **sudo** (standard on Ubuntu and Debian).
- For an **NVIDIA** card: its driver installed (`nvidia-smi` works). The installer adds NVIDIA's Container Toolkit so
  Ollama's container can use the card. **AMD** cards with ROCm work too (`/dev/kfd` present).

The sandbox VM and the LAN worker VM are Windows (Hyper-V) only for now. On Linux, use the console, the Kali tools,
the workbench, web search, Ollama, the agents, Ghidra and LibreChat.

## Install

```bash
git clone https://github.com/jamesccupps/ScopeLab.git
cd ScopeLab
./install.sh
```

(Or download `ScopeLab.tar.gz` from the [releases](https://github.com/jamesccupps/ScopeLab/releases), unpack it and
run `./install.sh` inside.) Keep the folder in a simple path without spaces, such as `~/ScopeLab`: the lab lives
there from now on.

The installer shows what it found about your computer, then asks what to install (a checklist if `whiptail` is
there, plain questions otherwise):

- **Local models with Ollama** (recommended): Ollama runs in a container next to the lab, so no port is opened on
  your computer. You pick a model to download now: everyday, unrestricted or security-tuned, sized for your
  graphics card ([models](models.md)).
- **Coding agents**: Claude Code, Gemini CLI and Antigravity CLI ([agents](agents.md)).
- **Ghidra**: the decompiler (5.5 GB).
- **LibreChat**: a second chat app ([LibreChat](librechat.md)).

Then it works through the steps:

| Step | Notes |
| --- | --- |
| Docker | Installs `docker.io` and its compose plugin if missing (asks first; uses sudo), starts it, and adds you to the `docker` group (takes effect at your next sign-in; until then the lab uses sudo). |
| NVIDIA Container Toolkit | Only with an NVIDIA card: adds NVIDIA's package source (asks first), installs the toolkit and tells Docker about it. |
| Settings | `.env` with new random secrets (mode 600), the folders, an empty scope, `.mcp.json` for Claude Code. |
| Downloads and build | 15 to 40 minutes the first time (the Kali tools are about 3 GB). |
| Start | The console answers at http://localhost:3090. |
| Model | The one you picked, into Ollama's container. |
| `scopelab` command | Linked into `~/.local/bin`, plus a *ScopeLab* menu entry that opens the console. |

The log is `state/install.log`. If it stops, fix what it says and run `./install.sh` again: it carries on.

### Without questions

```bash
./install.sh --parts agents,ghidra --model qwen3.5-9b --yes
```

`--parts` takes `agents`, `ghidra`, `librechat` and `noollama`; `--model` a model id from
`tools/console/app/models.json` or `none`.

## Day to day

```bash
scopelab start      # start the lab (and open http://localhost:3090 yourself)
scopelab stop       # stop it; your data stays (asks first if something is still working)
scopelab status     # what's running
scopelab update     # newest version, rebuilt; keeps your settings, keys and data
scopelab uninstall  # remove it (asks whether to delete your data too)
```

Docker starts the lab by itself after a reboot (its containers restart unless you stopped them).

## Notes

- **SELinux** (Fedora, RHEL and similar): the lab bind-mounts folders inside its own directory. If containers can't
  read them, either label the folder for containers (`chcon -Rt container_file_t ~/ScopeLab`) or run Docker with
  SELinux in permissive mode for it. Ubuntu and Debian don't need this.
- **Ollama already installed on the host?** The lab uses its own container instead, because Ollama on a Linux host
  listens only on 127.0.0.1, which containers can't reach. Your host's models aren't shared with it.
- **Remote machine?** The console listens on 127.0.0.1 only. From another computer, use an SSH tunnel
  (`ssh -L 3090:127.0.0.1:3090 you@server`) or [Tailscale](remote-access.md).

## Problems?

See [Troubleshooting](troubleshooting.md#installing).
