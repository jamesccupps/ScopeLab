# How it fits together

For the curious, and for anyone changing the code.

## The pieces

| Container / VM | What it is | Port (all on 127.0.0.1) |
| --- | --- | --- |
| `console` | The web app (Starlette + React/Vite), the chat engine, the findings store and its MCP tools, the web, sandbox, workbench and Ghidra/Burp gateways. The only service that writes the scope file. | 3090 (passphrase), 8102 to 8108 (tokens) |
| `kali` | The Kali tool server (MCP over streamable HTTP), its scope check, firewall and hash-chained audit log | 8101 (token) |
| `workbench` | Offline Linux box for code (`network_mode: none`); reached through a Unix socket on a shared volume | none |
| `workbench-proxy` | HTTPS proxy for package installs only (PyPI, PyTorch's index, npm) | none |
| `searxng` | The lab's own search engine | 8888 |
| `ollama` (profile, Linux) | Local models in a container | none |
| `agents` (profile) | Claude Code, Gemini CLI, Antigravity CLI and `agentd`, their run service, behind a firewall and an egress proxy | none (console calls it) |
| `ghidra` (profile) | pyghidra-mcp, headless | none (via console :8104) |
| `api`, `mongodb`, `meilisearch` (profile `librechat`) | LibreChat and its databases | 3080 |
| Sandbox VM (Hyper-V) | Ubuntu, host-only switch, INetSim + fake DNS, strace, tcpdump | 10.250.0.10 (SSH from the console) |
| LAN worker VM (Hyper-V) | Ubuntu + the same Kali image with host networking on your LAN | 10.251.0.10:8101 (token), SSH |

Optional parts are Compose **profiles** (`COMPOSE_PROFILES` in `.env`); the VMs are found by their keys in `keys/` and
the worker's address in `SCOPELAB_LAN_WORKER`. The console offers only the tool sources that are set up
(`toolbridge.not_set_up`).

## The source

```
docker-compose.yml          every service; settings come from .env (see .env.example)
docker-compose.nvidia.yml   GPU for the Ollama container (Linux), via COMPOSE_FILE
docker-compose.rocm.yml     AMD GPU for the Ollama container (Linux)
context/SCOPELAB.md           the context every model gets (rules, tools, workflow)
librechat.template.yaml     LibreChat's config; tools/sync_context.py renders librechat.yaml from it
install/                    installers (windows/, linux/), hardware check, scope.example.yaml
vms/                        Hyper-V setup for the sandbox and the LAN worker (PowerShell + cloud-init)
tools/common/scope.py       the scope check, shared by the console and Kali
tools/kali/                 Kali image: server.py (tools, jobs, /api), firewall.py, relay, discovery, firmware triage
tools/console/app/          the console: web.py (API, auth), chat.py (runs, SSE, storage), providers.py (model
                            APIs), toolbridge.py (MCP client), context.py (windows, compaction), team.py (helpers,
                            agents), findings_mcp.py, web_mcp.py, sandbox_mcp.py, workbench_mcp.py, workers.py (LAN
                            worker sync), localmodels.py + models.json (the Models page), keys.py (encrypted keys)
tools/console/ui/           the React app
tools/workbench/            runner.py (the socket server inside the workbench), pkgproxy.py
tools/agents/               the agents image, agentd.py, egress_proxy.py, sign-in helpers
tests/                      tests that run against a throwaway console with mock models
docs/                       this guide
```

## A chat turn

1. The page posts the message; `chat.run_chat` starts a background run and streams events (SSE) to the page.
2. It builds the model's instructions: the stored system prompt (`context/SCOPELAB.md` + the project, written when the
   chat was made), plus the *Building things* note and any mode notes, added on every turn.
3. It gathers tools from the chat's sources over MCP (`toolbridge.gather_tools`), fits the conversation into the
   model's window (`context.py`), and streams the model's reply (`providers.py`: the Anthropic SDK for Claude,
   OpenAI-compatible HTTP for everyone else).
4. Tool calls run against their servers; results are stored and fed back; repeat until the model answers.
5. Every step is stored as a chat message and an event (the Timeline). Claude's turns are stored raw and replayed
   unchanged.

## Data

The console's SQLite database (`/data/findings.db`, volume `findings-data`) holds projects, assets, services,
findings, notes, hand-offs, files and their hashes, chats, events (the Timeline), sessions and encrypted keys.
Files themselves are in `workspace/` on the host. Kali's audit log is a JSON-lines file in the `kali-audit` volume.

## Changing things

- Rebuild after a change: `docker compose up -d --build console` (or `kali`, `workbench`, `agents`).
- UI development: `npm run dev` in `tools/console/ui` (proxies /api to the running console on :3090).
- Test with a **throwaway console** on another port with its own database and mock models, never against your
  working lab: see `tests/README.md`.
- Machine-specific settings belong in `.env` and git-ignored files, never in tracked files.
- See [CONTRIBUTING.md](../CONTRIBUTING.md).
