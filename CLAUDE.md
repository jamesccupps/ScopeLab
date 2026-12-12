@context/SCOPELAB.md

# Working on ScopeLab with Claude Code

- Claude Code reaches the lab's tools through `.mcp.json` in this folder (the installer writes it: scopelab-kali on
  127.0.0.1:8101, scopelab-findings on 127.0.0.1:8102 and the rest, each with its own token).
- Never edit `scope/scope.yaml` to add a target: only the user adds targets. Reading it is fine.
- Never print or copy secrets from `.env`, `.mcp.json` or `keys/`.
- The audit log lives in the Kali container (`audit_recent`, or
  `docker exec scopelab-kali cat /var/log/seclab/audit.jsonl`); tools cannot change it.
- Layout: `docker-compose.yml` (all services; optional ones by profile), `.env.example` (every setting),
  `tools/common/scope.py` (scope check, shared), `tools/kali` (Kali image, tool server, firewall, /api for the console),
  `tools/console/app` (console API + findings MCP + store), `tools/console/ui` (React/Vite UI), `context/SCOPELAB.md`
  (the context every chat gets; LibreChat's copy is made by `tools/sync_context.py` from `librechat.template.yaml`),
  `install/` (installers, hardware check, model catalog), `vms/` (Hyper-V sandbox and LAN worker), `docs/` (guide).
- Machine-specific settings live in `.env` and git-ignored files, never in tracked files: the folder's path
  (`SCOPELAB_HOST_DIR`, shown through `scope.host_path()`), the LAN worker's address, Tailscale names, key paths.
- Rebuild after a change: `docker compose up -d --build kali console` (build context is `tools/`).
  UI dev: `npm run dev` in `tools/console/ui` (proxies /api to :3090).
- Console chat: `app/chat.py` (runs, SSE, storage), `app/providers.py` (Claude via the `anthropic` SDK; others
  via OpenAI-compatible HTTP; Jan and Ollama are local), `app/toolbridge.py` (MCP tools; `not_set_up()` leaves out
  optional parts that aren't installed), `app/keys.py` (AES-GCM with `SCOPELAB_CONSOLE_KEY`). Claude turns are stored
  raw and replayed unchanged; never rewrite stored chat history. Refusals are flagged, never re-routed to another
  model automatically. `app/context.py`: windows (Jan's router.preset.ini via the read-only mount /run/seclab/jan,
  learned limits in `model_limits`), trimming and summaries for non-Claude chats (a 'compacted' event; stored
  messages are never changed); loop guard and overflow parsing in providers.py. Test with a throwaway console and a
  mock model (no GPU), never against a local model server someone may be using.
- Workbench (`tools/workbench`, container `scopelab-workbench`): an offline Linux box where chats write and run code
  for anything. `network_mode: none`; its `runner.py` (root with only SETUID/SETGID/CHOWN/KILL/DAC_OVERRIDE/FOWNER)
  listens on a socket on the `workbench-sock` volume and runs commands as uid 1500 in `workspace/work/<project>`,
  one at a time, killing leftovers after each; it also does all writes and opens the project folder's permissions
  (the bind mount enforces owners: agents create 2001/0755 folders). The console's tools are `app/workbench_mcp.py`
  (:8108, source "workbench"). pip/npm installs go through `scopelab-workbench-proxy` (`pkgproxy.py`, own network,
  allowlist: PyPI, PyTorch's index, npm; public addresses only) via the runner's relay on 127.0.0.1:3128; kept on the
  `workbench-pkgs` volume. Commands run with `bash -c`, not `-lc` (a login shell resets PATH). Never weaken
  `network_mode: none` or add proxy hosts without the user's say. Not in LibreChat (console only).
- Helpers and agents: `app/team.py` (team__delegate; local helpers run through run_chat in sub-chats; agents stream
  from `tools/agents/agentd.py`). The agents container's firewall and proxy allowlist are the boundary: don't widen
  them (no general internet, no LAN) without the user's say. Never sign the agents in yourself: the user does.
- LAN worker (`vms/worker`): the same Kali image on the home network; the console's `app/workers.py` pushes the
  scope and pulls evidence. After a Kali rebuild, copy the image to the worker (`vms/worker/update.ps1`).
- Never set or reset the console passphrase; it's the user's. Test with a throwaway console instance on another
  port with its own database (`tests/`).

## Releasing

1. Bump `VERSION` and add the release to `CHANGELOG.md`; update the README and, when the screens changed, the pictures
   in `docs/images/` (the project page uses the same files).
2. Commit, push, wait for the Tests workflow to pass on every job.
3. Tag `vX.Y.Z` (annotated) and push the tag.
4. Make the archives from the tag (they hold only tracked files, so no settings or data):
   `git archive --format=zip --prefix=ScopeLab/ -o ScopeLab.zip vX.Y.Z` and
   `git archive --format=tar.gz --prefix=ScopeLab/ -o ScopeLab.tar.gz vX.Y.Z`.
5. Publish a GitHub release titled `ScopeLab X.Y.Z` with the notes and both files attached under exactly those names:
   the README, the project page, `Update ScopeLab` and `scopelab update` all use `releases/latest/download/ScopeLab.zip`
   (or `.tar.gz`).

The project page is `site/index.html`, published by `.github/workflows/pages.yml` when `site/` or `docs/images/`
change. Keep its SEO tags (title up to 60 characters, description up to 160, canonical, `og:*`, theme-color, image
sizes) and its "More tools" section. Commits are made as `James <148652101+jamesccupps@users.noreply.github.com>`.
