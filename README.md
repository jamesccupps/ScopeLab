# ScopeLab

[![Tests](https://github.com/jamesccupps/ScopeLab/actions/workflows/tests.yml/badge.svg)](https://github.com/jamesccupps/ScopeLab/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/jamesccupps/ScopeLab?label=release)](https://github.com/jamesccupps/ScopeLab/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Your own security lab, on your own computer. AI models (local ones on your graphics card, or cloud ones like
Claude, Gemini and GPT) work with real tools: Kali's scanners and analyzers, Ghidra, a sandbox VM for running
samples, a workbench for writing and running code, and web search. They touch **only the targets you allow**:
every tool call is checked against your scope, blocked by a firewall otherwise, and written to an audit log.

**[⬇ Download for Windows](https://github.com/jamesccupps/ScopeLab/releases/latest/download/ScopeLab.zip)**
(Windows 10 or 11) · **[Linux](docs/install-linux.md)** · [All releases](https://github.com/jamesccupps/ScopeLab/releases) ·
[Website](https://jamesccupps.github.io/ScopeLab/) · [Guide](docs/README.md)

![The chat: a model scanning an in-scope device with the Kali tools, each step on one line](docs/images/chat.png)

| Models sized to your PC | Your scope, enforced |
| --- | --- |
| ![The Local models page: picks for a 12 GB graphics card, with one-click downloads](docs/images/models.png) | ![The Targets page: the devices and networks the tools may touch](docs/images/targets.png) |

*The pictures show a made-up demo project, not a real network.*

## Install

**Windows:** download [ScopeLab.zip](https://github.com/jamesccupps/ScopeLab/releases/latest/download/ScopeLab.zip),
unzip it somewhere simple (for example `C:\ScopeLab`), and double-click **Install ScopeLab**. A window asks what you
want; the installer gets everything else (WSL 2, Docker Desktop and Ollama, through winget), builds the lab, downloads
a local model sized to your graphics card, and opens the console. The first install takes 20 to 60 minutes, mostly
downloads. [Step by step, with pictures](docs/install-windows.md).

![The installer's window: optional parts and a model picked for this PC](docs/images/installer.png)

**Linux** (Ubuntu 22.04+, Debian 12+; others with Docker already installed):

```bash
git clone https://github.com/jamesccupps/ScopeLab.git && cd ScopeLab && ./install.sh
```

[Linux guide](docs/install-linux.md). After installing, the console is at **http://localhost:3090**: choose a
passphrase and follow its *Get started* list.

**You need:** a 64-bit PC with virtualization turned on, 16 GB of memory (8 GB works with cloud models only), and
about 30 GB of free disk (more for bigger models). A graphics card with 8 GB or more makes local models useful;
without one, use a cloud model with your own API key.

## What it does

- **Chat with tools.** Pick any model, say what you want ("find out what runs on 192.168.1.50", or attach a
  capture, a firmware image or a program), and watch it work: each tool step is one plain line, with the full
  request and output a click away. Findings, assets and evidence are recorded as it goes.
- **Local models, picked for your hardware.** The installer and the *Local models* page read your graphics card and
  recommend three models that fit it: an everyday one, an unrestricted one (refusals removed by its maker) and a
  security-tuned one. One click downloads any of them. Jan's models work too, and llama.cpp's own server for the
  newest ones. [More](docs/models.md) · [Unrestricted models](#unrestricted-models)
- **Cloud models too:** Claude, Gemini, OpenAI, OpenRouter, xAI, DeepSeek, Mistral and Groq with your own keys
  (stored encrypted), and Claude Code, Gemini CLI or Antigravity CLI signed in with your own accounts.
- **Models working together.** A strong lead model can hand legwork to local models or to coding agents; a small
  local model can plan while helpers run the tools. Pick a chat's helper (say, Claude Code on Opus 5) or let the
  lead choose. Declines and flags always go to you, never quietly to another
  model.
- **Kali tools:** nmap, web probing and scanning (nuclei, nikto, ffuf), TLS checks, sqlmap, Exploit-DB search,
  capture analysis (tshark), firmware unpacking and triage (unblob, binwalk), a device shell (telnet/SSH), and a
  general shell with tcpdump, yara, hydra, john and more. [All tools](docs/tools.md)
- **Ghidra** (optional): import a program or firmware binary and decompile, cross-reference and search it.
- **Sandbox VM** (optional, Windows): run a sample for real in an isolated Linux VM with a fake internet, and get
  back what it did: processes, files, DNS lookups, traffic. ARM and MIPS programs run with their device's libraries.
- **LAN worker VM** (optional, Windows): Kali tools with their own address on your network, for discovery, UDP
  protocols and devices that need to connect back.
- **Workbench:** an offline Linux box where models write and run code for anything: parsers, decoders, scripts,
  calculations, charts.
- **Projects, findings and reports.** Work is organized per device, network or firmware; any chat and any model
  picks up where another stopped. Export a report when you're done.
- **A record of everything.** Every tool call, refusal and result goes into a hash-chained audit log; every file gets
  its SHA-256 when it arrives.

## Unrestricted models

Want a model that won't refuse? Community builds of open models have their refusals removed ("abliterated" or
"uncensored"), so they answer what the originals decline. ScopeLab runs them like any other model. There are two
ways to get one:

- **In ScopeLab:** the *Local models* page picks one that fits your graphics card (Gemma 4 Uncensored or Qwen
  abliterated, by size) and downloads it through Ollama with one click. **Another model** at the bottom of the page
  takes any GGUF on Hugging Face (`hf.co/<user>/<repo>:<quant>`).
- **Through [Jan](https://jan.ai):** paste the model's Hugging Face name into the search bar on Jan's **Hub** page
  (for example `huihui-ai/Huihui-Qwen3.8-27B-abliterated-GGUF`) and download it, or click **Use this model > Jan**
  on its Hugging Face page. Then turn on Jan's **Local API Server** and pick **Local (Jan)** in a chat.
  [Setting up Jan](docs/models.md#jan-instead-of-ollama)

They get the same tools, scope check, firewall and audit log as every other model. Use them for your own authorized
work: the scope still decides what the tools may touch. [Which one for your card](docs/models.md#the-picks-by-graphics-memory)

## How it keeps you (and others) safe

- **The scope.** The tools only touch the devices and networks on your *Targets* page. Anything else is refused
  before it runs and blocked by the Kali containers' firewall, whatever a model or a command tries. Only you add
  targets; a model can ask, and you get an Approve/Deny card.
- **Everything stays on your computer.** The console and every tool server listen on 127.0.0.1 only. The workbench has
  no network at all (package installs go through a proxy that allows only PyPI and npm). The coding agents reach
  only the model APIs.
- **Your keys are encrypted** with a secret that lives in `.env`, not in the database.
- **Nothing is re-routed behind your back.** When a model declines or is flagged, you see why and decide what's next.

Use ScopeLab only on systems you own or have written permission to test. [How the safety parts work](docs/safety.md)

## The guide

| | |
| --- | --- |
| [Install on Windows](docs/install-windows.md) · [Install on Linux](docs/install-linux.md) | [Getting started](docs/getting-started.md) |
| [A first project, step by step](docs/first-project.md) | [Local and cloud models](docs/models.md) |
| [Chat, helpers and agents](docs/chat.md) | [Targets and scope](docs/targets-and-scope.md) |
| [Tools](docs/tools.md) | [Sandbox VM](docs/sandbox.md) · [LAN worker VM](docs/lan-worker.md) |
| [Phone and laptop access](docs/remote-access.md) | [Updating, backups, uninstalling](docs/updating.md) |
| [Troubleshooting and FAQ](docs/troubleshooting.md) | [How it fits together](docs/architecture.md) |

## Contributing

Bug reports and ideas are welcome: [open an issue](https://github.com/jamesccupps/ScopeLab/issues). For code, see
[CONTRIBUTING.md](CONTRIBUTING.md); security problems go through [SECURITY.md](SECURITY.md), not public issues.

## License

[MIT](LICENSE). ScopeLab builds on other projects (Kali Linux, Ghidra, SearXNG, Ollama, LibreChat and others),
each under its own license: [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). Downloaded models come with their
makers' licenses, shown on the Local models page.
