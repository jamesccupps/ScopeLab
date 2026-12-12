# Security policy

ScopeLab gives AI models real security tools, so its own boundaries matter: the scope check, the firewalls, the audit
log, the isolation of the workbench, the agents and the sandbox, and who can reach the console.

## Reporting a vulnerability

Please don't open a public issue. Use GitHub's private vulnerability reporting: **Security → Report a
vulnerability** on this repository. Only the maintainer sees it. Include what an attacker could do and from where
(another web site, your network, a model's tool call, a malicious file or web page), the steps to reproduce, and the
version (`VERSION` in the folder, or the commit).

You should hear back within a week.

## What counts

- **Getting a tool to touch something out of scope**: a command, host name, encoding or redirect that the scope check
  misses *and* the firewall lets through; anything that changes the scope, the firewall or the audit log without the
  user.
- **Escaping an isolation boundary**: the workbench reaching a network, the package proxy reaching hosts other than
  its allowlist, the agents' shells reaching the internet or the LAN, a sample in the sandbox VM reaching anything
  beyond its fake internet.
- **Reaching the console or the tool servers** from another computer, another web site (CSRF, DNS rebinding) or a
  tailnet device that isn't on the list, or getting past the passphrase.
- **Getting secrets out**: API keys, agents' tokens, vendor-account secrets (to a model, a log, the Timeline or
  evidence), or the `.env` secrets.
- **Prompt injection that crosses a boundary**: content in a web page, file or tool output that makes the lab do
  something the user's scope or settings don't allow (a model being *persuaded* to try is expected; the boundary
  holding is the point).
- **Tampering with the audit log or evidence** without the verification noticing.

## What doesn't

- **Anyone with access to the computer** running the lab (its files, Docker, an administrator account): the lab
  trusts its host.
- **Targets the user put in scope**: testing them is the purpose.
- **What a model says**, including unrestricted models, as long as the boundaries above hold.
- **The bundled tools and images themselves** (Kali packages, Ghidra, SearXNG, LibreChat, Ollama, the agents):
  report those to their own projects ([THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) links them), unless the
  problem is in how ScopeLab sets them up.

## Using ScopeLab responsibly

ScopeLab is for testing systems you own or have written permission to test. Using it against anyone else's
systems is illegal in most places.
