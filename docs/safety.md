# How the safety parts work

ScopeLab gives AI models real tools. These are the parts that keep that safe for you and for everyone else's systems.
None of them depends on a model behaving well.

## The scope check and the firewall

- **Before anything runs**, the Kali tool server checks every target in a tool call (addresses, networks, host names,
  and addresses found inside free-form commands) against `scope/scope.yaml`, and refuses with a clear message if one
  isn't in scope.
- **The firewall is the real boundary.** The Kali containers (and the LAN worker VM, as a whole) run an outgoing
  firewall that allows only the scope, DNS, and their own management link. It's set before the tools start; the
  container refuses to start if it can't be set; it re-reads the scope every few seconds. Whatever a command tries,
  packets to anything else are dropped.
- **The tools run unprivileged.** Commands run as an unprivileged user that can't change the firewall or the audit
  log.
- **Only you edit the scope.** The console's Targets page is the only writer; models can only *ask* (an Approve/Deny
  card), and approvals end by themselves.

## The audit log

Every tool call, refusal and result is written to an append-only log in the Kali container, **hash-chained**: each
entry carries the SHA-256 of the one before, so a changed or removed entry shows. The console's Timeline verifies the
chain (the PC's Kali and the LAN worker's). Files get their SHA-256 and MD5 when they arrive; the console can re-hash
any file and flags changes.

## What's reachable from where

| Part | Network |
| --- | --- |
| Console and tool servers | Listen on **127.0.0.1 only** (ports 3090, 8101 to 8108). Other computers can't reach them unless you set up [remote access](remote-access.md). |
| Kali (PC) | Outgoing: the scope and DNS only. |
| LAN worker VM | Outgoing: the scope, DHCP and DNS only. Managed over a host-only link; nothing listens on your network's side. |
| Workbench | **No network at all.** Package installs go through a separate proxy that allows only HTTPS to PyPI, PyTorch's index and npm, on public addresses. |
| Coding agents | Their shells reach only the lab's tool servers; the internet only through a proxy allowing their model APIs. |
| Sandbox VM | Host-only switch: no internet, no LAN. Samples see only a fake internet. |
| Console's own web reading | Public addresses only; never your network, the lab's services or your tailnet. |
| Ollama (Linux) | In a container on the lab's network; no published port. |

## Your keys and passphrase

- The console passphrase is stored as a scrypt hash. Sessions are cookies for this site only; requests from other
  sites are refused (host and origin checks).
- API keys, the agents' tokens and vendor-account secrets are encrypted (AES-GCM) with `SCOPELAB_CONSOLE_KEY`, which
  lives in `.env`, not in the database. A copy of the database alone doesn't reveal them. The page only ever shows
  their last four characters.
- Vendor-account secrets are never shown to models: models write `{{secret:NAME}}` and the console fills the value in
  only for that vendor's domain, then blanks it out of replies, the Timeline and saved evidence.
- `.env`, `.mcp.json` and `keys/` hold secrets: keep them private, out of backups you share, and never commit them
  (the repository's `.gitignore` excludes them).

## Models and declines

- **Nothing is re-routed by itself.** When a model declines or its provider flags a request, the chat shows it,
  says why, and records it. Continuing with another model happens only when you choose it. A helper that declines or
  is flagged stops further hand-offs in that turn.
- **Unrestricted models** answer things others decline, but they get exactly the same tools, scope, firewall and
  audit log.
- **Prompt injection**: web pages, files and tool output are data. The models are told so, and the boundaries above
  hold even if a model is tricked.

## What it doesn't protect against

- **Mistakes in your scope.** If you put a system in scope that isn't yours, the tools will test it. Only add what
  you own or may test.
- **Disruption to systems in scope.** Models ask before disruptive steps, but scans can still upset fragile devices
  (building automation, old embedded systems). Start with passive steps; test outside working hours.
- **A compromised computer.** ScopeLab runs on your computer and trusts it.
- **Sandbox escapes.** The sandbox VM is isolated, but don't run samples you suspect target Hyper-V itself.

## Reporting a security problem

See [SECURITY.md](../SECURITY.md).
