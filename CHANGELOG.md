# Changelog

## Unreleased

- **Local (llama.cpp)**: chats can use llama.cpp's own server (llama-server, port 8080) for models Ollama and Jan
  can't run yet, such as Qwen4 or GGUFs in several parts, including several models on one server that load when a
  chat asks and unload when idle. The console reads each model's context size, and sends only thinking levels the
  model's template has (Qwen4 has no *medium*). [How](docs/models.md#llamacpps-own-server-for-models-ollama-and-jan-cant-run-yet)
- **Local models page: newer models through llama.cpp**: three tested Qwen4 picks (everyday, unrestricted, security-
  tuned) with their files, measured speed, whether your llama.cpp server has them, and their `models.ini` lines.
  `tools/llamacpp/` has an example `models.ini` and start scripts for Windows and Linux.
- **Local engines make room for each other**: before a chat's local model runs, the console asks llama.cpp's server
  and Ollama to unload theirs (Jan can't be asked; eject its model in Jan).
- **Helper menu**: chats with Helpers or Tools through helpers on get a menu in the header to pick who does the
  hand-offs (Claude Code with your sign-in, on its default model or on Opus 5.5, Opus 5 or Sonnet 5.5; an API
  model; a local model). The console sends every hand-off to the pick; if it isn't ready, nothing is handed off.
  Opus 5 joins the API models for helpers and quick questions.
- **Edit and send again**: change any of your messages and the chat carries on from it; what came after is kept,
  folded, as a record no model sees. A flag offers "Edit your message and try again" and "Try again as it was".
- **Flags keep what the model was doing** when safeguards stopped it (its thinking, text and the step it was
  starting), shown on the flag for you only; before, the stopped step's thinking was lost.
- **Claude Code turns say what paid for them**: "your Claude plan, not charged" with your sign-in, or "charged to your
  Anthropic API key" without one. The dollar figure is Claude Code's estimate at API prices either way.
- **After a flag, continue with Claude Code on another model** (it was only offered when Claude Code wasn't the
  one flagged, so the choice fell to API models, which run on the API key's organization, not your Claude sign-in).
- **Claude Code as the lead: pick the exact model** (Opus 5.5, Opus 5, Opus 4.8, Sonnet 5.5, Haiku 5.5), not only Claude
  Code's newest Opus, Sonnet or Haiku. New Claude Code chats start on Opus 5.5.
- `SCOPELAB_HELPER_MODEL` and `SCOPELAB_QUICK_MODEL` in `.env` now reach the console (the default helper and the
  quick-question model).
- The README, the website and the model guide say where to get unrestricted models: the *Local models* page or Jan.

## 0.9.0 (2026-12-12, first public release)

The first public version of ScopeLab: a security lab where AI models (local and cloud) use real tools, only against
the targets you allow.

- **Installers**: one-click install on Windows (WSL 2, Docker Desktop and Ollama through winget, a choices window,
  carries on after restarts) and a script for Linux (Docker, the NVIDIA Container Toolkit, Ollama in a container).
  Start, stop, update and uninstall shortcuts (Windows) and the `scopelab` command (Linux).
- **Local models sized to your hardware**: the installer reads your graphics card; the new *Local models* page
  recommends an everyday, an unrestricted and a security-tuned model for it, with one-click downloads into Ollama and
  the fit of every model in the catalog.
- **Getting started**: a first-steps card on the Overview and a Help page in the console; a full guide in `docs/`.
- **Optional parts**: coding agents, Ghidra, LibreChat (Compose profiles), the sandbox VM and the LAN worker VM
  (scripted Hyper-V setup in `vms/`, with Ubuntu's image checked against its SHA-256 list and the VMs' host keys made
  in advance). The console only offers what's installed.
- **The console**: chat with any model and the lab's tools (Kali, findings, web search, workbench, Ghidra, sandbox,
  Burp), helpers and coding agents, side by side comparisons, compaction for local models, cut-off detection, the
  *Building things* note, projects, findings, assets, jobs, the Timeline with audit-log verification, hand-offs,
  reports, encrypted keys, Tailscale access for listed devices.
- **Safety**: the scope check and firewall on the Kali containers and the LAN worker, temporary allowances only with
  your approval, a hash-chained audit log, an offline workbench, locked-down agents, an isolated sandbox VM;
  declines and flags go to you and are never re-routed.
