# LibreChat (optional)

[LibreChat](https://www.librechat.ai) is a second chat app with the same lab tools (Kali, findings, web, Ghidra,
sandbox, Burp, the workspace files). The console's own chat does everything it does and more (helpers, the
workbench, the Models page, compaction for local models), so most people don't need it. It's there if you already
like LibreChat.

## Turning it on

Tick **LibreChat** in the installer (Windows), or `./install.sh --parts librechat` (Linux; add your other parts too),
or add `librechat` to `COMPOSE_PROFILES` in `.env` and run the installer again.

Then open **http://localhost:3080**, register your account (registration is on so you can; it only answers on
this computer), and set `ALLOW_REGISTRATION=false` in `.env` afterwards (then `docker compose up -d api`).

## Models and tools

- In LibreChat, cloud providers ask for your key the first time you pick them (stored in LibreChat, separately from
  the console's keys).
- **Local (Ollama)** and **Local (Jan)** endpoints list your local models.
- The **ScopeLab** group in the model menu holds presets that start with the lab's context.
- Turn on the ScopeLab tools per chat (the MCP servers menu).

## Its config

`librechat.yaml` is made from `librechat.template.yaml` by `tools/sync_context.py`, which keeps only the parts your lab
has and copies `context/SCOPELAB.md` into the presets. Add your own presets in `librechat.local.json`:

```json
[{"name": "my-qwen", "label": "Qwen 27B, local", "endpoint": "Local (Ollama)", "model": "qwen3.8:27b"}]
```

Then run `python tools/sync_context.py` (Windows without Python: see the script's header) and
`docker compose restart api`.
