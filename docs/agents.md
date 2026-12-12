# Coding agents: Claude Code, Antigravity CLI, Gemini CLI

The optional **agents** part runs three command-line coding agents in a locked container. A chat's lead model can
hand them sub-tasks (chip **Helpers**), and Claude Code can lead a whole chat signed in as you. They're strong at
writing and running scripts (decoders, parsers, brute-forcers for data you own) and at long multi-step work.

## What they can reach

- **The lab's tools**, with the same scope check, firewall and audit log as every other model.
- **Their own shell** in the container: it can't reach targets, your network or the internet. Network work goes
  through the lab's tools.
- **The internet only for their model's API**, through a proxy that allows just those hosts (its log:
  `docker exec scopelab-agents cat /var/log/agents/egress.log`).
- **Files**: the workspace read-only (evidence and samples), and a work folder per project
  (`workspace/work/<project>/agents/`).

They run as an unprivileged user that can't change the firewall.

## Signing in

Each agent uses **your own account or key**; ScopeLab never signs them in for you. **Models & keys > Agents** shows
how each one signs in right now.

### Claude Code

Either:

- **Your Claude subscription** (uses your plan instead of API credits): in a terminal on the lab's computer run
  ```
  docker exec -it -u agent scopelab-agents /opt/agents/claude-token.sh
  ```
  open the link it prints, sign in with your Claude account, paste the code back, then paste the token it prints
  into **Models & keys > Agents > Claude Code sign-in token**.
- or **an Anthropic API key** (Models & keys > Anthropic): used when there's no token.

### Antigravity CLI (Google)

Either:

- **Your Google account** (free accounts get a weekly quota): run
  ```
  docker exec -it -u agent scopelab-agents /opt/agents/agy-login.sh
  ```
  pick the Google sign-in, open the link, sign in, paste the code back, then type `/quit`.
- or **a Gemini API key** (Models & keys > Google Gemini).

### Gemini CLI

Needs a **Gemini API key** (Models & keys > Google Gemini). Google stopped Gemini CLI for personal Google sign-ins on
June 18, 2026; Antigravity CLI is its successor for those.

## Using them

- **As helpers**: in a chat with the Helpers chip, the lead hands a sub-task to `agent:claude-code`,
  `agent:antigravity` or `agent:gemini-cli`. Each run is a sub-chat under the lead's chat, with every step shown.
  You can also just ask: "have Claude Code write a decoder for this protocol and test it on the capture".
- **Claude Code as the lead**: pick **Claude Code (your sign-in)** as the chat's model. Its session carries on
  between turns.
- **Budget**: a Claude Code helper run on API credits stops at a spending limit (default $2 a hand-off; the lead can
  set it per task).

## Claude Code on your own computer

The installer writes `.mcp.json` in the ScopeLab folder, so Claude Code opened in that folder (outside the container)
can use the lab's tools too, with the same scope and audit log. Approve the ScopeLab servers when it asks.
