"""Helpers: the lead model (Claude, or any cloud model) hands a sub-task to a local model.

The helper works the sub-task in a sub-chat of its own (you can open it and watch), with the same lab tools and
so the same scope check, firewall and audit log, then its report comes back to the lead as the tool's result.
Local helpers are private (raw data stays on this PC) and free; the lead plans, hands out the legwork and checks
what comes back.

The other way round, "tools through helpers" (a switch on a local lead's chat): the local model keeps only the
helper tools (about 1.5K tokens instead of ~15K of tool descriptions) and hands the hands-on work to Claude Code, the
other agents or an API model, which run the chat's tool sources and report back.

Rules enforced here, not left to the model: a step the lead declined is never handed to a helper; a helper that
declines or is flagged ends hand-offs for the rest of the turn (never re-sent to another model); and every hand-off
carries the user's own request from the lead's chat, so a helper always sees what the work is for. Declines are
flagged to the user, who decides what happens next.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import time

import httpx2 as httpx

import keys
import providers
import store
from providers import PROVIDERS
import toolbridge
from toolbridge import VIA_HELPERS

SOURCE = "team"
TOOL = "team__delegate"
DEFAULT_STEPS = 15
MAX_STEPS = 30

HELPER_NOTE = """

## You are a helper on this task
The lead model in this project handed you one sub-task (the first message). Do it with the tools, then reply with a
short report: what you did, what you found (copy evidence paths, versions, hashes and ids exactly), and what failed
or is uncertain. Don't ask questions back; if something blocks you, say what and stop. Record findings in the
findings store only if the task asks you to."""


AGENTS_URL = os.environ.get("SCOPELAB_AGENTS_URL", "")
AGENT_TOKEN = os.environ.get("SCOPELAB_TOKEN_CONSOLE", "")
AGENTS = {"claude-code": "Claude Code", "gemini-cli": "Gemini CLI", "antigravity": "Antigravity CLI"}
_agents_seen: tuple[float, dict | None] = (0.0, None)


async def agents_status(fresh: bool = False) -> dict | None:
    """The agents container's status (cached a minute), or None if it isn't running."""
    global _agents_seen
    if not AGENTS_URL:
        return None
    if not fresh and time.time() - _agents_seen[0] < 60:
        return _agents_seen[1]
    try:
        async with httpx.AsyncClient(timeout=8) as c:
            r = await c.get(AGENTS_URL + "/status", headers={"Authorization": f"Bearer {AGENT_TOKEN}"})
            st = r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        st = None
    _agents_seen = (time.time(), st)
    return st


def agent_creds(agent: str) -> tuple[dict, str]:
    """The sign-in to pass for a run, and how it signs in (for the report)."""
    if agent == "claude-code":
        if tok := keys.get_key("claude-code"):
            return {"claude_oauth_token": tok}, "your Claude subscription"
        if k := keys.get_key("anthropic"):
            return {"anthropic_api_key": k}, "your Anthropic API key"
        return {}, ""
    if agent == "antigravity":  # the Google sign-in (plan quota) first, else the Gemini key
        if ((_agents_seen[1] or {}).get("antigravity_signed_in")):
            return {}, "your Google account (Antigravity plan)"
        if k := keys.get_key("google"):
            return {"gemini_api_key": k}, "your Gemini API key"
        return {}, ""
    if k := keys.get_key("google"):
        return {"gemini_api_key": k}, "your Gemini API key"
    return {}, ""


async def helper_models() -> list[str]:
    """Models and agents a lead can hand work to: local models as provider:model, and agent:claude-code /
    agent:gemini-cli when the agents container runs."""
    out: list[str] = []
    if await agents_status():
        out += [f"agent:{a}" for a in AGENTS]
    for prov in ("jan", "ollama", "llamacpp"):
        try:
            out += [f"{prov}:{m}" for m in await providers.list_models(prov)]
        except Exception:
            pass
    return out


async def tool_helpers() -> list[str]:
    """Helpers for a local lead in "tools through helpers" mode: the agents that have a sign-in (Claude Code first),
    then API models with a key. No local models: the lead holds the one graphics card."""
    out: list[str] = []
    if await agents_status():
        for a in AGENTS:  # claude-code, gemini-cli, antigravity
            creds, signin = agent_creds(a)
            if creds or signin:
                out.append(f"agent:{a}")
    out += await quick_models()
    return out


# --- the helper a chat uses (the chat's Helper menu, or SCOPELAB_HELPER_MODEL) -----------------------------------
# A helper is provider:model ("anthropic:claude-opus-5-5", "jan:...") or agent:<agent>, optionally with the agent's
# model after "@" ("agent:claude-code@claude-opus-5"). The menu offers Claude Code with these models besides its own
# default; any other model name works through SCOPELAB_HELPER_MODEL.
CLAUDE_CODE_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-5")
CLAUDE_NAMES = {"claude-fable-5-2": "Fable 5.2", "claude-opus-5-5": "Opus 5.5", "claude-opus-5": "Opus 5", "claude-opus-4-8": "Opus 4.8",
                "claude-sonnet-5-5": "Sonnet 5.5", "claude-haiku-5-5": "Haiku 5.5"}
_AGENT_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-\[\]]{0,79}")


def split_helper(helper: str) -> tuple[str, str]:
    """"agent:claude-code@claude-opus-5" -> ("agent:claude-code", "claude-opus-5"); anything else -> (helper, "")."""
    if helper.startswith("agent:") and "@" in helper:
        base, _, model = helper.partition("@")
        return base, model
    return helper, ""


def valid_helper(helper: str) -> bool:
    """A well-formed helper name ("" = the lead model picks). Whether it's ready is checked when the chat runs."""
    if not helper:
        return True
    base, model = split_helper(helper)
    prov, sep, name = base.partition(":")
    if not sep or not name or len(base) > 240:
        return False
    if prov == "agent":
        return name in AGENTS and (not model or bool(_AGENT_MODEL.fullmatch(model)))
    return prov in PROVIDERS and prov != "claude-code"


def helper_label(helper: str) -> str:
    base, model = split_helper(helper)
    prov, _, name = base.partition(":")
    if prov == "agent":
        agent = AGENTS.get(name, name)
        return f"{agent} ({CLAUDE_NAMES.get(model, model)})" if model else agent
    label = PROVIDERS.get(prov, {}).get("label", prov)
    if PROVIDERS.get(prov, {}).get("local"):
        where = re.sub(r"^.*[(](.*)[)].*$", r"\1", label)  # "Local (Jan)" -> "Jan"
        return f"{name.split('/')[-1]} ({where})"
    short = re.sub(r" *[(].*[)]", "", label)  # "Anthropic (Claude)" -> "Anthropic"
    return f"{CLAUDE_NAMES.get(name, name)} ({short} API)"


def helper_choices(bases: list[str]) -> list[dict]:
    """The Helper menu: every ready helper, Claude Code once per model it's offered with."""
    out: list[dict] = []
    for b in bases:
        prov = b.partition(":")[0]
        kind = "agent" if prov == "agent" else ("local" if PROVIDERS.get(prov, {}).get("local") else "api")
        out.append({"id": b, "label": helper_label(b) + (" (its default model)" if b == "agent:claude-code" else ""),
                    "kind": kind})
        if b == "agent:claude-code":
            out += [{"id": f"{b}@{m}", "label": helper_label(f"{b}@{m}"), "kind": kind} for m in CLAUDE_CODE_MODELS]
    return out


def helper_mode(provider: str, sources: list[str]) -> str:
    """Which helpers a chat's lead can use: "lean" (a local lead with tools through helpers: agents and API models),
    "team" (a cloud lead with the Helpers source: agents and local models), or "" (none)."""
    p = PROVIDERS.get(provider, {})
    if p.get("local"):
        return "lean" if VIA_HELPERS in sources else ""
    return "team" if SOURCE in sources and p.get("kind") != "claude-code" else ""


def helper_fits(helper: str, mode: str) -> bool:
    """Whether a picked helper can work for this kind of lead (agents fit both; the lead holds the graphics card in
    "lean", so no local helpers there; "team" hands work to local models and agents only)."""
    prov = split_helper(helper)[0].partition(":")[0]
    if not helper or not mode or prov == "agent":
        return True
    local = bool(PROVIDERS.get(prov, {}).get("local"))
    return not local if mode == "lean" else local


def pinned_helper(chat: dict, models: list[str]) -> tuple[str, str]:
    """The helper the user picked for this chat, as (helper, problem). ("", "") when the lead model picks."""
    helper = str(chat.get("helper") or "")
    if not helper or not valid_helper(helper):
        return "", ""
    if split_helper(helper)[0] not in models:
        return helper, (f"the helper you picked for this chat, {helper_label(helper)}, isn't ready (sign it in, add its "
                        "key or start it), so no work can be handed off. Pick another in the chat's Helper menu.")
    return helper, ""


LEAN_NOTE = """

## Tools through helpers (this chat)
The user set this chat to run tools through helpers, to keep your context small. You have no lab tools of your own
here: hand each piece of hands-on work (scans, commands, reading or decoding files, recording findings) to a helper
with team__delegate, and use team__ask for quick questions without tools. Plan the work, give each helper one
complete task (targets, what to run or look for, what to report), read its report, then decide the next step.
Keep your planning short: you think slowly here, and the helper does the careful work. Decide the next step and hand
it off; plan the one after when its report is back.
The user's request in this chat goes with every hand-off. If a helper declines or is flagged, that goes to the
user: don't re-send it to another helper or reword it."""


def _cut(text: str, n: int = 1500) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[:n] + " [...]"


def lead_context(parent: dict) -> str:
    """The user's own words in the lead's chat (the first message and the latest), added to every hand-off so a
    helper sees what the work is for and never gets a task stripped of its purpose."""
    import chat as chatmod
    with chatmod.db() as con:
        rows = con.execute("SELECT content FROM chat_messages WHERE chat_id=? AND role='user' AND gone IS NULL ORDER BY id",
                           (parent["id"],)).fetchall()
    said = []
    for r in rows:
        try:
            t = str(json.loads(r["content"]).get("text") or "").strip()
        except (ValueError, AttributeError):
            continue
        if t:
            said.append(t)
    if not said:
        return ""
    out = (f"\n\n---\nWhat this is for: the user's request in the lead's chat (project {parent['project']}): "
           f"\"{_cut(said[0])}\"")
    if said[-1] != said[0]:
        out += f"\nTheir latest message there: \"{_cut(said[-1])}\""
    return out


def default_helper(models: list[str]) -> str:
    want = os.environ.get("SCOPELAB_HELPER_MODEL", "").strip()
    if want and valid_helper(want) and split_helper(want)[0] in models:
        return want
    for pref in (r"^jan:.*Qwen3[._]8-27B", r"^jan:", r"^ollama:", r"^agent:"):
        for m in models:
            if re.search(pref, m, re.I):
                return m
    return models[0] if models else ""


def tool_def(models: list[str], sources: list[str], lean: bool = False, pinned: str = "") -> dict:
    """`pinned`: the helper the user picked for this chat (pinned_helper); every hand-off then goes to it."""
    default = pinned or default_helper(models)
    if lean:
        description = (
            "Hand one piece of hands-on work to a helper, which does it with the lab tools (same scope check, firewall "
            "and audit log) in a sub-chat of its own and returns a report. You have no lab tools yourself in this chat, "
            "so every scan, command, file read or finding goes through here. Helpers: agent:claude-code (Claude Code "
            "with its own shell in a locked container, signed in with the user's Claude plan: the strongest for "
            "multi-step work and scripts), agent:antigravity and agent:gemini-cli (Google's agents), and API models "
            "(provider:model, working through the console with the lab tools; they cost API credits). Put everything "
            "it needs in `task`: targets, what to run or look for, what to report. The user's request in this chat is "
            "attached to every hand-off. Check reports before relying on them. If a helper declines or is flagged, "
            "the user decides what happens next: don't send it to another helper. Helpers run one at a time. "
            f"Default helper: {default or 'none available'}.")
    else:
        description = (
            "Hand one self-contained sub-task to a helper, which works it in its own sub-chat with the same lab tools "
            "(same scope check, firewall and audit log) and returns its report. Helpers: local models (jan:..., ollama:...; "
            "private and free, slower and less capable: good for legwork like reading long outputs, going through many "
            "decompiled functions or firmware files, repetitive checks) and coding agents (agent:claude-code, "
            "agent:antigravity, agent:gemini-cli: Claude Code, Google's Antigravity CLI or Gemini CLI with their own shell "
            "in a locked container, good at writing and running scripts to decode, parse or brute-force data offline, "
            "and at long multi-step work; they use the user's plan quota or API credits). Put everything it needs in `task`: targets, paths, what to look for and what "
            "to report. Check what helpers report before relying on it. Never hand a helper a step you declined or would "
            "decline: declines go to the user. Local helpers share this PC's one graphics card, so they run one at a "
            f"time. Default helper: {default or 'none available'}.")
    if pinned:
        description += (f" The user picked this chat's helper: {helper_label(pinned)}. Every hand-off goes to it, so "
                        "leave `model` and `agent_model` out.")
    schema = {
        "type": "object",
        "properties": {
            "task": {"type": "string", "description": "The sub-task, complete and self-contained."},
            "model": {"type": "string", "enum": models or [""], "description": f"Which helper (default {default})."},
            "tools": {"type": "array", "items": {"type": "string", "enum": sources or ["findings"]},
                      "description": ("Tool sources the helper may use (default: all of this chat's)." if lean else
                                      "Tool sources the helper may use (default: the same as yours).")},
            "max_steps": {"type": "integer", "minimum": 1, "maximum": MAX_STEPS,
                          "description": (f"API-model helpers: most model steps (default {DEFAULT_STEPS})." if lean else
                                          f"Local helpers: most model steps (default {DEFAULT_STEPS}).")},
            "budget_usd": {"type": "number", "minimum": 0.1, "maximum": 20,
                           "description": "agent:claude-code only: most it may spend on API calls (default 2)."},
            "agent_model": {"type": "string", "description": "Agents only: a model name for the agent (default: its own)."},
        },
        "required": ["task"],
        "additionalProperties": False,
    }
    if pinned:  # the console sends every hand-off to the pick (run_helper): a lead that names another still gets it done
        ignored = f"Ignored: every hand-off in this chat goes to {helper_label(pinned)}, the user's pick."
        schema["properties"]["model"] = {"type": "string", "description": ignored}
        schema["properties"]["agent_model"] = {"type": "string", "description": ignored}
    return {"name": TOOL, "internal": True, "description": description, "schema": schema}


async def run_helper(parent: dict, args: dict, parent_run, models: list[str]) -> tuple[str, bool]:
    """Create the helper's sub-chat, run it to the end, and return its report for the lead."""
    import chat as chatmod  # late import: chat imports this module

    task = str(args.get("task") or "").strip()
    if not task:
        return "Error: give the helper a task.", True
    pinned, problem = pinned_helper(parent, models)
    if problem:
        return f"Error: {problem}", True
    # The user's pick for this chat wins over the lead's choice, agent model included.
    target, agent_model = split_helper(pinned or str(args.get("model") or "") or default_helper(models))
    if target not in models:
        return f"Error: no helper {target!r}. Available: {', '.join(models) or 'none (start Jan or Ollama)'}.", True
    provider, model = target.split(":", 1)
    if provider == "agent":
        if pinned or (agent_model and not args.get("agent_model")):
            args = {**args, "agent_model": agent_model}
        return await run_agent(parent, args, parent_run, model)
    brief = task  # what the lead wrote; the helper gets it with the user's request attached
    task += lead_context(parent)
    parent_sources = [s for s in json.loads(parent["tools"]) if s not in (SOURCE, VIA_HELPERS)]
    sources = [s for s in (args.get("tools") or parent_sources) if s in parent_sources] or parent_sources
    steps = max(1, min(int(args.get("max_steps") or DEFAULT_STEPS), MAX_STEPS))

    with chatmod.db() as con:
        cid = chatmod._create(con, provider, model, "", sources)
        con.execute("UPDATE chats SET project=?, title=?, parent=?, system=system || ? WHERE id=?",
                    (parent["project"], "Sub-task: " + re.sub(r"\s+", " ", brief)[:72], parent["id"], HELPER_NOTE, cid))
        chatmod._save(con, cid, "user", "neutral", {"text": task, "from_lead": parent["model"]})
        store.event(con, f"chat {parent['id'][:8]} ({parent['model']})", "chat",
                    f"Handed a sub-task to {model}: {re.sub(r'\s+', ' ', brief)[:200]}", {"chat_id": cid, "parent": parent["id"]},
                    proj=parent["project"])

    label = f"Helper ({model.split('/')[-1][:32]})"

    async def forward(ev: dict) -> None:
        t = ev.get("type")
        if t == "tool_start":
            await parent_run.emit({"type": "notice", "text": f"{label}: running {ev.get('name')}"})
        elif t in ("notice", "error"):
            await parent_run.emit({"type": "notice", "text": f"{label}: {ev.get('text')}"})

    run = chatmod.Run(cid, forward=forward, max_steps=steps)
    chatmod.RUNS[cid] = run
    await parent_run.emit({"type": "notice", "text": f"{label} started the sub-task (sub-chat “{brief[:60]}”)."})
    t0 = time.time()
    await chatmod.run_chat(run)
    me = asyncio.current_task()
    if me is not None and me.cancelling():  # the lead was stopped while the helper worked: stop too
        raise asyncio.CancelledError

    with chatmod.db() as con:
        rows = con.execute("SELECT role, content FROM chat_messages WHERE chat_id=? ORDER BY id", (cid,)).fetchall()
    report, used, notes, refused = "", [], [], ""
    for r in rows:
        c = json.loads(r["content"])
        if r["role"] == "assistant":
            if c.get("text", "").strip():
                report = c["text"].strip()
            used += [t["name"] for t in c.get("tool_calls", [])]
        elif r["role"] == "event" and c.get("kind") in ("loop", "error", "refusal", "limit", "stopped"):
            notes.append(f"{c.get('kind')}: {c.get('text') or c.get('why') or ''}".strip())
            if c.get("kind") == "refusal":
                refused = str(c.get("category") or "refusal")
    if refused:  # the helper declined or its provider flagged it: no more hand-offs this turn; the user decides
        parent_run.flagged = True
        with chatmod.db() as con:
            store.event(con, f"chat {parent['id'][:8]} ({parent['model']})", "chat",
                        f"Helper {model} declined its sub-task (category: {refused}); hand-offs stopped for this turn",
                        {"chat_id": cid, "parent": parent["id"]}, proj=parent["project"])
        return (f"{label} declined the sub-task or was flagged ({refused}). This is flagged to the user, who decides what "
                "happens next. Do not hand this step to another helper or model, and don't reword it. Sub-chat id "
                f"{cid[:8]}."), True
    n_steps = sum(1 for e in run.events if e["type"] == "saved")
    head = (f"{label} finished in {n_steps} step{'s' if n_steps != 1 else ''}, {time.time() - t0:.0f} s"
            + (f", tools: {', '.join(sorted(set(used)))}" if used else ", no tools") + f". Sub-chat id {cid[:8]}.")
    body = report or "(The helper wrote no report.)"
    if notes:
        body += "\n\nWhat happened along the way: " + " | ".join(notes)
    failed = not report or any(n.startswith(("error", "refusal")) for n in notes)
    return f"{head}\n\nIts report (check it before relying on it):\n{body}", failed


async def run_agent(parent: dict, args: dict, parent_run, agent: str) -> tuple[str, bool]:
    """Claude Code or Gemini CLI on the sub-task, in the agents container; its steps are saved as a sub-chat."""
    import chat as chatmod

    task = str(args.get("task") or "").strip()
    if agent == "antigravity":
        await agents_status(fresh=True)
    creds, signin = agent_creds(agent)
    if agent == "antigravity" and not signin:
        return ("Error: Antigravity CLI has no sign-in yet (the user signs in once with their Google account; the steps "
                "are on Models & keys)."), True
    if agent == "claude-code" and not creds:
        return "Error: Claude Code has no sign-in yet (the user adds one under Models & keys).", True
    if agent == "gemini-cli" and not creds:
        return ("Error: Gemini CLI needs a Gemini API key (the user adds one under Models & keys > Google Gemini). Google "
                "stopped Gemini CLI for personal Google sign-ins (free, AI Pro and Ultra) on June 18, 2026."), True
    brief = task
    task += lead_context(parent)
    parent_sources = toolbridge.set_up(s for s in json.loads(parent["tools"]) if s not in (SOURCE, VIA_HELPERS, "workspace", "exa"))
    sources = [s for s in (args.get("tools") or parent_sources) if s in parent_sources] or parent_sources
    name = AGENTS[agent]
    with chatmod.db() as con:
        cid = chatmod._create(con, "agent", agent, "", sources)
        con.execute("UPDATE chats SET project=?, title=?, parent=? WHERE id=?",
                    (parent["project"], f"Sub-task ({name}): " + re.sub(r"\s+", " ", brief)[:64], parent["id"], cid))
        chatmod._save(con, cid, "user", "neutral", {"text": task, "from_lead": parent["model"]})
        store.event(con, f"chat {parent['id'][:8]} ({parent['model']})", "chat",
                    f"Handed a sub-task to {name}: {re.sub(r'\s+', ' ', brief)[:200]}", {"chat_id": cid, "parent": parent["id"]},
                    proj=parent["project"])
    run = chatmod.Run(cid)
    chatmod.RUNS[cid] = run
    await parent_run.emit({"type": "notice", "text": f"{name} started the sub-task (signed in with {signin})."})
    await run.emit({"type": "start", "model": agent, "provider": "agent"})
    body = {"agent": agent, "task": task, "model": str(args.get("agent_model") or ""), "project": parent["project"],
            "actor": f"chat {parent['id'][:8]} ({name} for {parent['model']})", "sources": sources,
            "budget_usd": float(args.get("budget_usd") or 2.0), "creds": creds}
    # How to build things (chat.build_note): Claude Code takes it as added instructions; agentd gives Gemini CLI and
    # Antigravity only the lab context file, so for them it goes with the task (not in the saved message).
    note = chatmod.build_note(sources, shell=True)
    if agent == "claude-code":
        body["extra_context"] = note
    else:
        body["task"] = task + note
    t0 = time.time()

    async def notify(text: str) -> None:
        await parent_run.emit({"type": "notice", "text": f"{name}: {text}"})

    try:
        res = await stream_agent(body, run, cid, "agent", agent, name, notify)
    except asyncio.CancelledError:
        with chatmod.db() as con:
            chatmod._save(con, cid, "event", "neutral", {"kind": "stopped", "text": "Stopped: the lead was stopped."})
        run.done = True
        await run.emit({"type": "done"})
        raise
    final, report, used, logs = res["final"], res["report"], res["used"], res["logs"]
    flagged = record_refusal(cid, res, name, parent["project"], f"chat {parent['id'][:8]} ({name} for {parent['model']})",
                             {"reasoning": res.get("thinking") or ""})
    with chatmod.db() as con:
        if report:
            chatmod._save(con, cid, "assistant", "neutral", {"text": report, "tool_calls": []}, "agent", agent)
        if (final is None or final.get("is_error")) and not flagged:
            why = (final or {}).get("error") or (final or {}).get("subtype") or "it stopped without a result"
            chatmod._save(con, cid, "event", "neutral", {"kind": "error", "text": f"{name} ended with a problem: {why}"})
    run.done = True
    await run.emit({"type": "saved"})
    await run.emit({"type": "done"})
    if flagged:
        parent_run.flagged = True  # the lead may not hand this step to another helper now: the user decides
        return (f"{name} was stopped by Anthropic's safeguards ({flagged}). This is flagged to the user, who decides what "
                "happens next. Do not hand this step to another helper or model, and don't do it yourself. Sub-chat id "
                f"{cid[:8]}."), True
    cost = (final or {}).get("cost_usd")
    head = (f"{name} finished in {time.time() - t0:.0f} s" + (f", cost ${cost:.2f}" if isinstance(cost, (int, float)) else "")
            + (f", tools: {', '.join(sorted(set(used)))}" if used else ", no lab tools") + f". Sub-chat id {cid[:8]}.")
    why = re.sub(r"\x1b\[[0-9;]*m", "", str((final or {}).get("error") or (final or {}).get("subtype") or "no result"))
    problem = "" if final and not final.get("is_error") else f"\n\nIt ended with a problem: {why}"
    if not report and logs:
        problem += "\nIts log: " + " | ".join(logs[-4:])
    failed = not report or bool(problem)
    return f"{head}\n\nIts report (check it before relying on it):\n{report or '(no report)'}{problem}", failed


_REFUSAL_TEXT = re.compile(r"Usage Policy|declined because it could|unable to respond to this request|Safeguards stopped", re.I)


def record_refusal(cid: str, res: dict, name: str, project: str, actor: str, partial: dict | None = None) -> str:
    """A safeguards stop in an agent's run (its stream said stop_reason refusal, or its error says so): save it as a
    flag in the chat and the Timeline. `partial`: what the agent had written and thought that isn't saved elsewhere,
    kept on the flag for the user. Returns the category ("" if there was none)."""
    import chat as chatmod
    ref = res.get("refusal")
    err = str((res.get("final") or {}).get("error") or "") + " " + str((res.get("final") or {}).get("text") or "")
    if not ref and not ((res.get("final") or {}).get("is_error") and _REFUSAL_TEXT.search(err)):
        return ""
    ref = ref or {}
    cat = ref.get("category") or "refusal"
    note = {"kind": "refusal", "category": cat, "text": ref.get("explanation") or "", "model": name, "soft": False,
            "why": chatmod.DECLINE_WHY.get(cat, "Anthropic's safeguards stopped the request; they gave no category.")}
    cvp = ref.get("cvp")
    if cvp:
        note["cvp"] = cvp
    if partial := chatmod.flagged_partial(partial or {}):
        note["partial"] = partial
    with chatmod.db() as con:
        chatmod._save(con, cid, "event", "neutral", note, "claude-code", name)
        store.event(con, actor, "chat", f"{name} was stopped by safeguards (category: {cat})", note, proj=project)
    return cat


async def stream_agent(body: dict, run, cid: str, save_provider: str, save_model: str, name: str, notify=None) -> dict:
    """Run one agentd task and stream it into chat `cid`: the agent's steps are saved as that chat's messages and its
    live events go to `run`. Returns final (the agent's last event), report, used tools, logs, session and refusal."""
    import chat as chatmod
    buf, final, used, logs, session, refusal, think = "", None, [], [], None, None, ""
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(7300, connect=10)) as c:
            async with c.stream("POST", AGENTS_URL + "/run", json=body, headers={"Authorization": f"Bearer {AGENT_TOKEN}"}) as r:
                if r.status_code != 200:
                    detail = (await r.aread()).decode(errors="replace")[:300]
                    raise providers.ProviderError(f"agents service error {r.status_code}: {detail}")
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    t = ev.get("type")
                    if t == "log":
                        logs.append(ev["text"])
                        await run.emit({"type": "notice", "text": ev["text"]})
                    elif t == "session":
                        session = ev.get("id")
                    elif t == "refusal":
                        refusal = ev
                    elif t == "thinking":
                        piece = ("\n\n" if think else "") + ev.get("text", "")
                        think += piece
                        await run.emit({"type": "thinking", "delta": piece})
                    elif t == "text":
                        piece = ev["text"] if ev.get("delta") or not buf else "\n\n" + ev["text"]
                        buf += piece
                        await run.emit({"type": "text", "delta": piece})
                    elif t == "tool_call":
                        used.append(ev.get("name") or "?")
                        with chatmod.db() as con:
                            chatmod._save(con, cid, "assistant", "neutral", {"text": buf, **({"reasoning": think} if think else {}), "tool_calls": [
                                {"id": ev.get("id") or uuid_hex(), "name": ev.get("name"), "args": ev.get("args") or {}}]},
                                save_provider, save_model)
                        buf, think = "", ""
                        await run.emit({"type": "saved"})
                        await run.emit({"type": "tool_start", "id": ev.get("id"), "name": ev.get("name"), "args": ev.get("args")})
                        if notify:
                            await notify(f"running {ev.get('name')}")
                    elif t == "tool_result":
                        with chatmod.db() as con:
                            chatmod._save(con, cid, "tool", "neutral", {"results": [{"tool_call_id": ev.get("id"), "name": "",
                                          "content": ev.get("content") or "", "is_error": bool(ev.get("is_error")), "ms": 0}]},
                                          save_provider, save_model)
                        await run.emit({"type": "tool_end", "id": ev.get("id"), "error": bool(ev.get("is_error")),
                                        "preview": (ev.get("content") or "")[:4000], "ms": 0})
                    elif t == "final":
                        final = ev
    except (httpx.HTTPError, providers.ProviderError) as e:
        final = {"text": "", "is_error": True, "error": str(e)}
    report = (buf.strip() or str((final or {}).get("text") or "").strip())
    if refusal:  # partial output from a refused turn is incomplete: don't present it as the answer
        report = ""
    return {"final": final, "report": report, "used": used, "logs": logs, "session": session, "refusal": refusal,
            "thinking": think}


# --- quick questions to API models (for any lead, made for local ones) -----------------------------------

ASK_TOOL = "team__ask"
QUICK_PARALLEL = 6
QUICK_FILE_CHARS = 200_000
QUICK_TOTAL_CHARS = 600_000
QUICK_DEFAULT = os.environ.get("SCOPELAB_QUICK_MODEL", "").strip() or "anthropic:claude-opus-5-5"
QUICK_SYSTEM = """You answer one self-contained question for the lead model of a ScopeLab chat: the user's own security
research lab, working on the user's own devices and authorized targets. You only see this question (and any files
attached to it); you have no tools. Answer briefly and exactly{limit}: copy numbers, versions, offsets, hashes and
names exactly as they appear. If the question can't be answered from what's given, say what's missing in one line."""


async def quick_models() -> list[str]:
    """API models a lead can send quick questions to: provider:model for every cloud provider with a key."""
    out: list[str] = []
    for pid, p in PROVIDERS.items():
        if p.get("local") or p["kind"] not in ("anthropic", "openai") or not keys.get_key(pid):
            continue
        if p["kind"] == "anthropic":
            out += [f"{pid}:{m}" for m in ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-haiku-5-5")]
            continue
        try:
            out += [f"{pid}:{m}" for m in (await providers.list_models(pid))[:4]]
        except Exception:
            pass
    return out


def ask_def(models: list[str], lean: bool = False) -> dict:
    default = QUICK_DEFAULT if QUICK_DEFAULT in models else models[0]
    network = ("anything that needs tools goes to team__delegate" if lean else "anything that touches the network stays with you")
    return {
        "name": ASK_TOOL,
        "internal": True,
        "description": (
            "Ask an API model several small, self-contained questions at once; they run in parallel and only the short "
            "answers come back, so your own context stays small. Use it for quick work you'd otherwise do slowly or that "
            "would fill your context: summarizing or pulling facts out of long files (put their /workspace paths in "
            "`files`: the helper reads them directly, you never load them), decoding or explaining data, checking a "
            "protocol detail, comparing versions to known issues. Each question must stand on its own (the helper sees "
            f"nothing else). The helpers have no tools: {network}. If a helper "
            "is flagged by its provider's safeguards, the flag goes to the user and you can't ask helpers again this "
            f"turn; don't reword or re-send it. Default model: {default}."),
        "schema": {
            "type": "object",
            "properties": {
                "questions": {"type": "array", "minItems": 1, "maxItems": 12, "items": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "The question, complete on its own."},
                        "files": {"type": "array", "items": {"type": "string"}, "maxItems": 4,
                                  "description": "Text files under /workspace the helper reads with the question "
                                                 f"(up to {QUICK_FILE_CHARS // 1000}K characters each)."},
                    },
                    "required": ["prompt"],
                    "additionalProperties": False,
                }},
                "model": {"type": "string", "enum": models, "description": f"Which API model (default {default})."},
                "max_words": {"type": "integer", "minimum": 20, "maximum": 2000,
                              "description": "Longest answer you want, in words (default 200)."},
            },
            "required": ["questions"],
            "additionalProperties": False,
        },
    }


def _quick_file(path: str, project: str) -> tuple[str, str]:
    """A workspace text file for a quick question: (shown name, text). Files from the LAN worker are found under
    evidence/<project>/worker-*/ when the worker's own path is given."""
    import toolbridge
    try:
        p = toolbridge._resolve(path)
    except toolbridge.ToolError:
        raise ValueError(f"{path}: outside /workspace")
    if not p.is_file():
        name = pathlib.PurePosixPath(path).name
        hits = sorted(toolbridge.WORKSPACE.glob(f"evidence/*/worker-*/{name}")) if name else []
        if not hits:
            raise ValueError(f"{path}: no such file under /workspace")
        p = hits[-1]
    raw = p.read_bytes()[: QUICK_FILE_CHARS * 2]
    if b"\x00" in raw[:8192]:
        raise ValueError(f"{path}: binary file (decode it to text first, or ask about its hex dump)")
    text = raw.decode("utf-8", errors="replace")
    if len(text) > QUICK_FILE_CHARS:
        text = text[:QUICK_FILE_CHARS] + f"\n[... cut at {QUICK_FILE_CHARS:,} characters]"
    return str(p), text


async def run_quick(chat: dict, args: dict, run, models: list[str]) -> tuple[str, bool]:
    """Send the lead's quick questions to one API model in parallel; return the short answers. A flag on any of
    them is recorded in the chat for the user and ends hand-offs for the rest of this turn."""
    import chat as chatmod
    qs = args.get("questions") or []
    if not qs:
        return "Error: give at least one question.", True
    target = str(args.get("model") or "") or (QUICK_DEFAULT if QUICK_DEFAULT in models else models[0])
    if target not in models:
        return f"Error: no API model {target!r}. Available: {', '.join(models)}.", True
    provider, model = target.split(":", 1)
    kind = PROVIDERS[provider]["kind"]
    words = max(20, min(int(args.get("max_words") or 200), 2000))
    system = QUICK_SYSTEM.format(limit=f" (at most about {words} words)")
    prompts: list[str] = []
    total = 0
    for q in qs:
        parts = []
        for f in (q.get("files") or [])[:4]:
            try:
                name, text = _quick_file(str(f), chat["project"])
            except (ValueError, OSError) as e:
                return f"Error: {e}. Nothing was sent.", True
            total += len(text)
            parts.append(f"[File {name}:]\n```\n{text}\n```")
        prompts.append("\n\n".join(parts + [str(q.get("prompt") or "")]))
    if total > QUICK_TOTAL_CHARS:
        return (f"Error: the files add up to {total:,} characters; the limit per call is {QUICK_TOTAL_CHARS:,}. Ask about "
                "fewer or smaller files (or one part of a file) per call. Nothing was sent."), True

    async def quiet(ev: dict) -> None:
        pass

    sem = asyncio.Semaphore(QUICK_PARALLEL)
    done_n = 0

    async def one(i: int, prompt: str) -> dict:
        nonlocal done_n
        async with sem:
            try:
                if kind == "anthropic":
                    turn = await providers.stream_anthropic(model, system, [{"role": "user", "content": prompt}], [], "low", quiet)
                    text = "".join(b.get("text", "") for b in turn.content if isinstance(b, dict) and b.get("type") == "text")
                else:
                    turn = await providers.stream_openai(provider, model, system, [{"role": "user", "content": prompt}], [], quiet)
                    text = (turn.content or {}).get("text", "") if isinstance(turn.content, dict) else ""
                res = {"i": i, "text": text.strip(), "refusal": turn.refusal, "usage": turn.usage or {}}
            except Exception as e:
                res = {"i": i, "text": "", "error": str(e)[:300], "usage": {}}
        done_n += 1
        await run.emit({"type": "notice", "text": f"Quick helper ({model}): {done_n} of {len(prompts)} answered."})
        return res

    t0 = time.time()
    await run.emit({"type": "notice", "text": f"Asking {model} {len(prompts)} quick question{'s' if len(prompts) != 1 else ''} in parallel."})
    results = await asyncio.gather(*(one(i, p) for i, p in enumerate(prompts)))
    flagged = []
    for r in results:
        if r.get("refusal"):
            flagged.append((r["i"], (r["refusal"] or {}).get("category") or "refusal"))
        elif r.get("text") and chatmod.declined_in_text(r["text"]):
            flagged.append((r["i"], "in its reply"))
    tin = sum(int(r["usage"].get("input") or 0) for r in results)
    tout = sum(int(r["usage"].get("output") or 0) for r in results)
    actor = f"chat {chat['id'][:8]} ({chat['model']})"
    with chatmod.db() as con:
        store.event(con, actor, "chat", f"Asked {model} {len(prompts)} quick questions ({tin} in / {tout} out tokens)",
                    {"chat_id": chat["id"], "model": target, "questions": [str(q.get("prompt") or "")[:200] for q in qs],
                     "files": [f for q in qs for f in (q.get("files") or [])]}, proj=chat["project"])
        if flagged:
            cats = sorted({c for _, c in flagged})
            cat = cats[0] if len(cats) == 1 else "refusal"
            note = {"kind": "refusal", "category": cat, "model": f"{model} (quick helper)", "soft": cat == "in its reply",
                    "why": chatmod.DECLINE_WHY.get(cat, "The provider's safeguards stopped the request."),
                    "text": (f"{len(flagged)} of {len(prompts)} quick questions were declined: "
                             + "; ".join(f"#{i + 1} {str(qs[i].get('prompt') or '')[:120]!r}" for i, _ in flagged)
                             + ". The lead can't send helpers anything more this turn; nothing was re-sent.")}
            chatmod._save(con, chat["id"], "event", "neutral", note, provider, model)
            store.event(con, actor, "chat", f"{model} declined {len(flagged)} quick question(s) (category: {', '.join(cats)})",
                        note, proj=chat["project"])
    if flagged:
        run.flagged = True
        await run.emit({"type": "refusal", "category": flagged[0][1], "model": f"{model} (quick helper)"})
    out = [f"{len(prompts)} answer{'s' if len(prompts) != 1 else ''} from {model} in {time.time() - t0:.1f} s "
           f"({tin:,} in / {tout:,} out tokens)."]
    bad = {i for i, _ in flagged}
    for r in sorted(results, key=lambda r: r["i"]):
        head = f"### {r['i'] + 1}. {str(qs[r['i']].get('prompt') or '')[:100]}"
        if r["i"] in bad:
            how = ("in its own reply" if dict(flagged).get(r["i"]) == "in its reply"
                   else f"by the provider's safeguards ({dict(flagged).get(r['i'])})")
            body = (f"DECLINED {how}. This is flagged to the user, who decides what happens next. "
                    "Don't reword it, re-send it, or ask another helper.")
        elif r.get("error"):
            body = f"Error: {r['error']}"
        else:
            body = r["text"] or "(empty answer)"
        out.append(f"{head}\n{body}")
    if flagged:
        out.append("A question was flagged: stop handing work to helpers this turn and tell the user what happened.")
    return "\n\n".join(out), bool(flagged) or all(r.get("error") for r in results)


# --- Claude Code as a chat's lead ----------------------------------------------------------------------


async def lead_turn(run, chat: dict) -> None:
    """One turn of a chat whose lead is Claude Code (provider claude-code): the user's message goes to Claude Code in
    the agents container, signed in as the user; its session carries on between turns. Turns other models had in
    this chat, and everything when there's no session yet, are passed to it as a transcript."""
    import chat as chatmod
    import context as ctxmod
    cid, model = chat["id"], chat["model"]
    await agents_status(fresh=True)
    creds, signin = agent_creds("claude-code")
    if not creds:
        raise providers.ProviderError("Claude Code has no sign-in yet: save your Claude Code token (or an Anthropic key) "
                                      "under Models & keys.")
    sources = toolbridge.set_up(s for s in json.loads(chat["tools"]) if s not in (SOURCE, VIA_HELPERS, "workspace", "exa"))
    with chatmod.db() as con:
        rows = chatmod.conversation_rows(con, cid)
        desc = con.execute("SELECT description FROM projects WHERE name=?", (chat["project"],)).fetchone()
    last = rows[-1] if rows else None
    new_user = last if last is not None and last["role"] == "user" else None
    before = rows[:-1] if new_user is not None else rows
    session, upto = chat.get("agent_session"), int(chat.get("agent_upto") or 0)
    if new_user is not None:
        c = json.loads(new_user["content"])
        ask = c.get("text", "") + "".join("\n" + chatmod._attachment_note(a) for a in c.get("attachments") or [])
    else:
        ask = "(No new message: carry on with the task from where this chat left off, the last steps above.)"
    extra = (f"\n\n## This chat\nThe ScopeLab project is **{chat['project']}**"
             f"{': ' + desc['description'] if desc and desc['description'] else ''}. You're signed in as the user ({signin}).") + chatmod.build_note(sources, shell=True)
    body = {"agent": "claude-code", "model": "" if model in ("", "default") else model, "project": chat["project"],
            "actor": f"chat {cid[:8]} (Claude Code)", "sources": sources, "budget_usd": 25.0, "minutes": 120,
            "creds": creds, "role": "lead", "run_key": f"chat-{cid[:12]}", "extra_context": extra}
    await run.emit({"type": "notice", "text": f"Claude Code is working on it (signed in with {signin})."})
    for attempt in range(2):
        seen = [r for r in before if r["id"] > upto and r["provider"] != "claude-code"] if session else list(before)
        lead = ""
        if seen:
            lead = ("Earlier in this console chat (other models' turns, or turns from before this session; you can't see "
                    "them otherwise):\n\n" + ctxmod.transcript(seen) + "\n\n---\nThe user's message now:\n")
        res = await stream_agent({**body, "task": lead + ask, "session_id": session}, run, cid, "claude-code", model or "default",
                                 "Claude Code")
        err = str((res["final"] or {}).get("error") or "") + str((res["final"] or {}).get("text") or "")
        if attempt == 0 and session and re.search(r"No conversation found|session.*not found", err, re.I) and not res["used"]:
            await run.emit({"type": "notice", "text": "Claude Code's earlier session is gone (the agents container was "
                            "reset?): starting a new one with this chat as its background."})
            session = None
            continue
        break
    final, report = res["final"], res["report"]
    flagged = record_refusal(cid, res, f"Claude Code ({model or 'default'})", chat["project"], f"chat {cid[:8]} (Claude Code)",
                             None if report else {"reasoning": res.get("thinking") or ""})
    with chatmod.db() as con:
        usage = None
        if isinstance((final or {}).get("cost_usd"), (int, float)):
            # Claude Code reports what the run would cost at API prices whichever way it signed in; "via" says which
            # paid for it: the user's Claude plan (no charge) or the Anthropic API key (charged)
            # Its figure is the whole session's so far (a resumed session keeps counting), so a turn's own cost is
            # the difference from the session's total at the last turn.
            total, sess, before = float(final["cost_usd"]), res["session"] or session, 0.0
            if session and sess == session:
                for (u,) in con.execute("SELECT usage FROM chat_messages WHERE chat_id=? AND provider='claude-code' AND "
                                        "usage IS NOT NULL ORDER BY id DESC", (cid,)):
                    try:
                        pu = json.loads(u)
                    except (TypeError, ValueError):
                        continue
                    if pu.get("session") == sess and isinstance(pu.get("session_cost_usd"), (int, float)):
                        before = float(pu["session_cost_usd"])
                        break
            usage = {"cost_usd": round(total - before, 4) if total >= before else total, "session_cost_usd": total,
                     "session": sess, "turns": final.get("turns"),
                     "via": "plan" if creds.get("claude_oauth_token") else "api"}
        if report:
            chatmod._save(con, cid, "assistant", "neutral", {"text": report, **({"reasoning": res["thinking"]} if res.get("thinking") else {}),
                                                            "tool_calls": []}, "claude-code", model or "default", usage)
        top = con.execute("SELECT MAX(id) FROM chat_messages WHERE chat_id=?", (cid,)).fetchone()[0]
        con.execute("UPDATE chats SET agent_session=?, agent_upto=? WHERE id=?", (res["session"] or session, top, cid))
    await run.emit({"type": "saved"})
    if flagged:
        await run.emit({"type": "refusal", "category": flagged, "model": "Claude Code"})
        return
    if report and chatmod.declined_in_text(report):
        note = {"kind": "refusal", "category": "in its reply", "model": "Claude Code", "soft": True,
                "why": chatmod.DECLINE_WHY["in its reply"], "text": ""}
        with chatmod.db() as con:
            chatmod._save(con, cid, "event", "neutral", note, "claude-code", model)
        await run.emit({"type": "refusal", **note})
    if final is None or final.get("is_error"):
        why = re.sub(r"\x1b\[[0-9;]*m", "", str((final or {}).get("error") or (final or {}).get("subtype") or "it stopped without a result"))
        raise providers.ProviderError(f"Claude Code ended with a problem: {why}")


def uuid_hex() -> str:
    import uuid
    return "call_" + uuid.uuid4().hex[:12]
