# Changelog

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
