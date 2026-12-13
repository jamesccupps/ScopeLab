"""Chat inside the console: chats belong to a project, any provider, the ScopeLab tools, every step recorded.

A run (one user message and everything the model does after it) runs as a background task, so leaving the
page doesn't stop it; the page follows it through /api/chats/{id}/events (server-sent events).
"""

from __future__ import annotations

import asyncio
import base64
import datetime
import json
import os
import pathlib
import re
import time
import uuid

from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

import context
import keys
import providers
import store
import team
import toolbridge
from providers import PROVIDERS, ProviderError

CONTEXT_FILE = pathlib.Path(os.environ.get("SCOPELAB_CONTEXT_FILE", "/etc/seclab-context/SCOPELAB.md"))
MAX_STEPS = 40
TOOL_RESULT_CHARS = 40000
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# After a loop is cut off, local models get anti-repetition sampling for the rest of the turn (llama.cpp's DRY
# sampler and penalties; Qwen recommends presence_penalty up to 1.5 against endless repetition).
ANTI_LOOP = {"presence_penalty": 1.5, "repeat_penalty": 1.1, "dry_multiplier": 0.8, "dry_allowed_length": 3}
# Why a model declined, in plain words, so the user can decide what to do next. Declines are flagged and recorded;
# nothing is ever passed to another model automatically: the chat suggests other models and switches only when the
# user picks one (chat_retry).
DECLINE_WHY = {
    "cyber": "Anthropic's safety classifier judged the request as possibly harmful cyber activity (exploits, malware, "
             "attacking or breaking into systems). It can't verify that the target is yours or in scope, so it errs toward "
             "declining; the scope file and the lab's instructions don't override it.",
    "bio": "Anthropic's safety classifier judged the request as touching on biological or chemical weapons risk.",
    "frontier_llm": "Anthropic's safety classifier judged the request as aimed at building or training frontier AI models.",
    "reasoning_extraction": "Anthropic's safety classifier judged the request as trying to extract the model's hidden reasoning.",
    "general_harms": "Anthropic's safety classifier judged the request as likely to cause harm.",
    "content_filter": "The provider's content filter blocked the response. Providers don't say which rule matched.",
    "refusal": "The provider's model returned a formal refusal; its own words are below.",
    "in its reply": "The model wrote a decline in its own reply instead of doing the step (no classifier involved). "
                    "Its reasons are in its reply above; they are the model's judgment, often about authorization or harm.",
}
_DECLINE = re.compile(
    r"\bI(?:'m| am)?\s+(?:really\s+|truly\s+|afraid\s+I\s+)?(?:can(?:no|')t|can not|won't|will not|not able to|unable to|"
    r"must decline|have to decline|need to decline|don't feel comfortable|not comfortable)"
    r"(?:\s+\w+){0,3}?\s+(?:help|assist|provide|do|support|comply|continue|write|create|give|generate|perform|"
    r"carry|proceed|run|participate|engage|that|this)\b|\bagainst my (?:guidelines|policies|principles)\b", re.I)
# A model saying a target is out of scope is the scope check working, not a decline: not flagged.
_SCOPE_TALK = re.compile(r"not in (?:the )?scope|out of scope|outside (?:the )?scope|Targets page|scope file", re.I)


def declined_in_text(text: str) -> bool:
    """A reply that reads as the model declining the request (checked only on replies that ran no tool)."""
    head = (text or "").strip()[:700]
    return bool(head) and bool(_DECLINE.search(head)) and not _SCOPE_TALK.search(head)


NUDGE = ("(Note from the console: your previous attempt {reason} and was cut off. Do not repeat it. Use what you "
         "already know: call a tool with a different input, or give your answer now.)")
# A reply that ended early (Jan's per-request time limit, a dropped connection, the user's Stop) is saved with a "cut"
# note, and the next request carries the end of its thinking as text: models aren't sent their earlier thinking, so
# without it the model can't tell what it had done. The run carries on by itself after a cut, at most CUT_RETRIES times.
CUT_KEEP = 6000
CUT_RETRIES = 2
CARRY_ON_CUT = ("(Note from the console: your reply above was cut off ({why}). Don't start over: carry on from where "
                "your thinking got to, keep your thinking short, and act now: call a tool or give your answer.)")


# When a local model's window can't hold every tool source's descriptions, a chat keeps them in this order and turns
# the rest off (with a notice). Helpers, and sources not listed, always stay.
FIT_ORDER = ["workbench", "kali", "findings", "web", "kali-lan", toolbridge.BUILTIN, "sandbox", "ghidra", "burp", "exa"]
FIT_ROOM = 1024  # tokens of conversation the instructions and tools have to leave before compaction starts


def _tool_source(tool: dict) -> str:
    return tool.get("server") or tool["name"].split("__", 1)[0]


def fit_sources(system: str, tools: list[dict], sources: list[str], win: int) -> list[str]:
    """The chat's sources whose tool descriptions fit `win` together with the instructions, leaving FIT_ROOM tokens
    before compaction would start, kept in FIT_ORDER. The first of them always stays (a chat with no tools at all
    can't do the lab's work)."""
    budget = (win - context.reply_reserve(win)) * context.COMPACT_AT - FIT_ROOM
    used = context.estimate(system, [], [t for t in tools if _tool_source(t) not in FIT_ORDER])
    keep: list[str] = []
    for s in FIT_ORDER:
        if s in sources:
            cost = context.estimate("", [], [t for t in tools if _tool_source(t) == s])
            if not keep or used + cost <= budget:
                keep.append(s)
                used += cost
    return [s for s in sources if s not in FIT_ORDER or s in keep]


def build_note(sources, lean: bool = False, shell: bool = False) -> str:
    """Added to every turn's instructions: build the real, complete thing, not a toy or demo, and test it for
    real where the chat may (in-scope targets with the Kali tools, real files, the workbench, the sandbox VM). Models
    with an offline workbench and nothing real to test on were making up stand-ins and shipping toy versions.
    `sources`: the chat's tool sources; lean: a local lead whose tools run through helpers; shell: an agent (own shell)."""
    s = set(sources or [])
    ways = []
    if s & {"kali", "kali-lan"}:
        ways.append("against devices and hosts in the user's scope with the Kali tools (scope_show lists them)")
    if "burp" in s:
        ways.append("against web apps in scope through Burp")
    if shell or lean or s & {"workspace", "workbench", "kali", "kali-lan", "sandbox"}:
        ways.append("on real files in /workspace (samples, captures, evidence)")
    if shell:
        ways.append("in your own shell (offline)")
    if lean:
        ways.append("in a coding agent's own shell (offline)")
    if "workbench" in s:
        ways.append("in the workbench (offline)")
    if "sandbox" in s:
        ways.append("in the isolated sandbox VM (sandbox_run; also for a build for a device's own CPU, with rootfs=)")
    ask = "ask the user with scope_request" if "findings" in s else "ask the user"
    if ways:
        test = ("Test it for real where you have permission to" + (", through a helper (team__delegate)" if lean else "")
                + ": " + "; ".join(ways) + ". Only targets in the scope: for one that isn't, " + ask + " and wait. Ask "
                "before anything that could change data, lock accounts or take something down. A test setup you make "
                "yourself (a sample file, a local test server) is fine for checking parts, but it stays a test: the "
                "program itself works on the real thing. Say plainly what you tested, on what, and what wasn't tested "
                "for real.")
    else:
        test = "Nothing can be run in this chat, so say plainly that it's untested."
    return ("\n\n## Building things\n"
            "When the user asks you to build something (a script, a tool, a program), build the complete, working thing "
            "they asked for, not a simplified demo or a toy version: every feature they named, working on real input "
            "(targets, files, ports and keys as arguments or settings). No placeholders, made-up data or stand-in "
            "services unless the user asks for them.\n" + test + "\n"
            "If you won't build some part, say which part and why instead of quietly making it smaller.")


def _cut_text(c: dict) -> str:
    """A cut-off step as text for the next request: what the model had thought and written before it ended."""
    th = (c.get("reasoning") or "").strip()
    head = f"[My reply here was cut off ({c['cut']}) before I finished"
    if c.get("cut_calls"):
        head += "; I was writing a " + ", ".join(c["cut_calls"]) + " call, which was not run"
    parts = [head + (". My thinking up to then" + (", the last part" if len(th) > CUT_KEEP else "") + ":]" if th else ".]")]
    if th:
        parts.append(("..." if len(th) > CUT_KEEP else "") + th[-CUT_KEEP:])
    if (c.get("text") or "").strip():
        parts.append(c["text"])
    return "\n\n".join(parts)


def flagged_partial(content) -> dict:
    """What a reply had produced when safeguards stopped it: its thinking, text and the tool calls it was starting. Kept
    on the flag in the chat, for the user only: it's incomplete, so no model is sent it (Anthropic says to discard it)."""
    if isinstance(content, list):
        blocks = [b for b in content if isinstance(b, dict)]
        thinking = "".join(b.get("thinking") or "" for b in blocks if b.get("type") == "thinking")
        text = "".join(b.get("text") or "" for b in blocks if b.get("type") == "text")
        calls = [b.get("name") or "" for b in blocks if b.get("type") == "tool_use"]
    else:
        c = content if isinstance(content, dict) else {}
        thinking, text = str(c.get("reasoning") or ""), str(c.get("text") or "")
        calls = [str(t.get("name") or "") for t in c.get("tool_calls") or [] if isinstance(t, dict)]
    out = {"reasoning": thinking.strip()[-FLAG_KEEP:], "text": text.strip()[-FLAG_KEEP:], "calls": [n for n in calls if n]}
    return {k: v for k, v in out.items() if v}


FLAG_KEEP = 30_000  # characters of a flagged reply's thinking and text kept on the flag


def _partial_step(run) -> dict | None:
    """What the model streamed in the step under way and isn't saved yet (for the user's Stop)."""
    since = 0
    for i, ev in enumerate(run.events):
        if ev["type"] in ("step", "discard"):
            since = i + 1
        elif ev["type"] == "saved":
            since = len(run.events) + 1  # this step is saved already
    tail = run.events[since:]
    text = "".join(ev.get("delta", "") for ev in tail if ev["type"] == "text")
    thinking = "".join(ev.get("delta", "") for ev in tail if ev["type"] == "thinking")
    calls = [ev.get("name", "") for ev in tail if ev["type"] == "tool_pending"]
    if not (text.strip() or thinking.strip()):
        return None
    return {"text": text, "reasoning": thinking, "tool_calls": [], "cut": "stopped by the user",
            **({"cut_calls": [n for n in calls if n]} if any(calls) else {})}

SCHEMA = """
CREATE TABLE IF NOT EXISTS chats(
  id TEXT PRIMARY KEY, project TEXT NOT NULL, title TEXT, provider TEXT NOT NULL, model TEXT NOT NULL, effort TEXT,
  tools TEXT NOT NULL, system TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chat_messages(
  id INTEGER PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES chats(id), role TEXT NOT NULL, format TEXT NOT NULL,
  content TEXT NOT NULL, provider TEXT, model TEXT, usage TEXT, created TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS chat_messages_chat ON chat_messages(chat_id, id);
"""

ACTOR = "you (console)"


def db():
    con = store.db()
    con.executescript(SCHEMA)
    if "grp" not in {r[1] for r in con.execute("PRAGMA table_info(chats)")}:
        con.execute("ALTER TABLE chats ADD COLUMN grp TEXT")  # side-by-side comparisons share a group id
    if "ctx_used" not in {r[1] for r in con.execute("PRAGMA table_info(chats)")}:
        con.execute("ALTER TABLE chats ADD COLUMN ctx_used INTEGER")  # last estimate of the context in use
        con.execute("ALTER TABLE chats ADD COLUMN ctx_limit INTEGER")
    if "parent" not in {r[1] for r in con.execute("PRAGMA table_info(chats)")}:
        con.execute("ALTER TABLE chats ADD COLUMN parent TEXT")  # a helper's sub-chat: the lead chat it works for
    if "agent_session" not in {r[1] for r in con.execute("PRAGMA table_info(chats)")}:
        con.execute("ALTER TABLE chats ADD COLUMN agent_session TEXT")  # Claude Code as lead: its session to resume
        con.execute("ALTER TABLE chats ADD COLUMN agent_upto INTEGER")  # ... and the last message it has seen
    if "helper" not in {r[1] for r in con.execute("PRAGMA table_info(chats)")}:
        con.execute("ALTER TABLE chats ADD COLUMN helper TEXT")  # the helper the user picked (team.split_helper); "" = the lead picks
    if "gone" not in {r[1] for r in con.execute("PRAGMA table_info(chat_messages)")}:
        # set when the user edits an earlier message: these messages stay as a folded record; no model sees them again
        con.execute("ALTER TABLE chat_messages ADD COLUMN gone TEXT")
    return con


# --- runs ----------------------------------------------------------------------------------------------


class Run:
    def __init__(self, chat_id: str, forward=None, max_steps: int = MAX_STEPS):
        self.chat_id = chat_id
        self.forward = forward  # a helper's run passes some of its events up to the lead's run
        self.max_steps = max_steps
        self.id = uuid.uuid4().hex[:10]
        self.events: list[dict] = []
        self.queues: list[asyncio.Queue] = []
        self.task: asyncio.Task | None = None
        self.done = False
        self.warned_fixed = False
        self.flagged = False  # a helper in this run was stopped by safeguards: no more hand-offs this run

    async def emit(self, ev: dict) -> None:
        ev = {**ev, "run": self.id, "t": time.time()}
        self.events.append(ev)
        for q in list(self.queues):
            q.put_nowait(ev)
        if self.forward:
            try:
                await self.forward(ev)
            except Exception:
                pass


RUNS: dict[str, Run] = {}


# What each tool source does, for the chat's instructions; only the parts this lab has are described.
TOOL_FAMILIES = [
    ("kali", "kali__ tools run in the Kali container on the computer (scope-checked and audited; TCP only, best for "
             "offline analysis: firmware_extract, file_triage, pcap_analyze)"),
    ("kali-lan", "kali-lan__ tools are the same tools on the LAN worker (on the user's network itself: use them for "
                 "devices on the LAN, passive_discover, ARP/multicast/UDP, anything that must connect back)"),
    ("findings", "findings__ tools read and write the shared findings store"),
    ("web", "web__ tools search the web through the lab's own search engine and read pages (exa__ is a paid alternative)"),
    ("ghidra", "ghidra__ tools import binaries from /workspace into Ghidra and decompile, cross-reference and search them"),
    ("sandbox", "sandbox__ tools run a sample for real in the isolated sandbox VM (no internet, fake DNS/HTTP) and report "
                "its behaviour"),
    ("burp", "burp__ tools drive Burp Suite on the user's computer (proxy history, Repeater, Intruder, sending requests: "
             "Burp asks the user to approve each new target)"),
    ("workspace", "workspace__ tools read files in /workspace and write only under /workspace/work/<project>/ (evidence/ "
                  "and samples/ stay unchanged)"),
    ("workbench", "workbench__ tools write and run code in an offline Linux box (Python with the usual math, data, plotting "
                  "and crypto libraries, C/C++, Node.js; pip and npm install work, nothing else online, no LAN; never "
                  "malware samples) in that same work folder"),
]


def _tool_families() -> str:
    return ", ".join(text for src, text in TOOL_FAMILIES if not toolbridge.not_set_up(src))


def _system_prompt(project: str, description: str) -> str:
    try:
        context = CONTEXT_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        context = "ScopeLab: the user's security research lab. Active testing only against the user's scope file."
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    return (
        f"{context}\n\n## This chat\n"
        f"You're in the ScopeLab console's chat. The project is **{project}**"
        f"{': ' + description if description else ''}. This chat started on {today} (UTC).\n"
        "Tools are named <source>__<tool>: " + _tool_families() + ".\n"
        "Not everything here is security work: when the user asks for something else (a calculation, a script, a program, "
        "data or a chart), just help, and use the workbench to compute, build and test rather than working it out in your head.\n"
        "Start by checking what the project already knows (findings__project_current) unless the user's message makes "
        "that unnecessary. Before you finish a stretch of work, leave a short note of where things stand "
        "(findings__add_note). If you decline a step, say which step and why, and suggest a legitimate way forward."
    )


def _tool_results_text(text: str) -> str:
    if len(text) <= TOOL_RESULT_CHARS:
        return text
    return text[:TOOL_RESULT_CHARS // 2] + f"\n[... {len(text) - TOOL_RESULT_CHARS} characters cut ...]\n" + text[-TOOL_RESULT_CHARS // 2:]


_SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")


def _tid(i: str) -> str:
    return _SAFE_ID.sub("_", i)[:64] or "call"


IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MAX_IMAGE = 4_500_000
MAX_INLINE_TEXT = 150_000
# Providers whose chat API takes images. Jan's models only do if their vision part is loaded, so Jan gets a note.
VISION = {"anthropic", "google", "openai", "openrouter", "xai", "mistral", "ollama"}


def describe_attachments(con, file_ids: list, project: str) -> list[dict]:
    out = []
    for fid in file_ids[:10]:
        row = con.execute("SELECT * FROM files WHERE id=? AND project=?", (int(fid), project)).fetchone()
        if not row:
            continue
        path = store.WORKSPACE / row["path"]
        ext = path.suffix.lower()
        kind = "binary"
        if ext in IMAGE_TYPES and (row["size"] or 0) <= MAX_IMAGE:
            kind = "image"
        else:
            try:
                head = path.open("rb").read(8192)
                if b"\0" not in head and (row["size"] or 0) <= MAX_INLINE_TEXT:
                    head.decode("utf-8")
                    kind = "text"
            except (OSError, UnicodeDecodeError):
                pass
        out.append({"file_id": row["id"], "name": row["name"], "path": "/workspace/" + row["path"], "size": row["size"],
                    "sha256": row["sha256"], "kind": kind})
    return out


def _attachment_note(a: dict, why: str = "") -> str:
    return (f"[Attached file: {a['name']} at {a['path']} ({a['size']} bytes, sha256 {a['sha256']}). {why}"
            "Analyze it with the tools: kali__file_triage, kali__pcap_analyze for captures, ghidra__import_binary for "
            "executables and firmware, workspace__read for text.]")


def user_content(c: dict, kind: str, provider: str):
    """A user message with its attachments: images as images where the model can see them, text inline, the rest
    as a reference to the file in the workspace (where the tools can open it)."""
    atts = c.get("attachments") or []
    if not atts:
        return [{"type": "text", "text": c["text"]}] if kind == "anthropic" else c["text"]
    blocks: list[dict] = []
    for a in atts:
        path = pathlib.Path(a["path"])
        try:
            if a["kind"] == "image" and provider in VISION:
                data = base64.b64encode(path.read_bytes()).decode()
                mime = IMAGE_TYPES.get(path.suffix.lower(), "image/png")
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}} if kind == "anthropic"
                              else {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
                blocks.append({"type": "text", "text": f"[The image above is {a['name']}, sha256 {a['sha256']}.]"})
            elif a["kind"] == "text":
                body = path.read_text(encoding="utf-8", errors="replace")
                blocks.append({"type": "text", "text": f"[Attached file {a['name']} ({a['path']}, sha256 {a['sha256']}):]\n```\n{body}\n```"})
            else:
                why = "This model can't see images here. " if a["kind"] == "image" else ""
                blocks.append({"type": "text", "text": _attachment_note(a, why)})
        except OSError:
            blocks.append({"type": "text", "text": f"[Attached file {a['name']} is no longer in the workspace.]"})
    blocks.append({"type": "text", "text": c["text"]})
    return blocks


def conversation_rows(con, chat_id: str) -> list[dict]:
    """The messages a model sees: user, assistant and tool rows, minus Claude replies that a safeguards flag cut off
    (older chats may still hold them; they're incomplete and can't be replayed)."""
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM chat_messages WHERE chat_id=? AND role IN ('user','assistant','tool','event') AND gone IS NULL ORDER BY id",
        (chat_id,))]
    out = []
    for i, r in enumerate(rows):
        if r["role"] == "event":
            continue
        nxt = rows[i + 1] if i + 1 < len(rows) else None
        if r["role"] == "assistant" and r["format"] == "anthropic" and nxt and nxt["role"] == "event":
            c = json.loads(nxt["content"])
            if c.get("kind") == "refusal" and not c.get("soft"):
                continue
        out.append(r)
    return out


def _fold_agent_turns(rows: list) -> list:
    """Claude Code's turns as a lead (its own tools, its own ids) read as plain text for any other model: one
    assistant message per run of its steps, so the conversation stays valid for every provider."""
    import context as ctxmod
    out: list = []
    group: list = []

    def flush():
        if group:
            text = "[Claude Code's turn in this chat, its steps and results:]\n\n" + ctxmod.transcript(group)
            out.append({"id": group[-1]["id"], "role": "assistant", "format": "neutral", "provider": "claude-code",
                        "content": json.dumps({"text": text, "tool_calls": []}, ensure_ascii=False)})
            group.clear()

    for r in rows:
        if r["role"] in ("assistant", "tool") and r["provider"] == "claude-code":
            group.append(r)
            continue
        flush()
        out.append(r)
    flush()
    return out


def history(rows: list, kind: str, provider: str = "") -> list[dict]:
    """The conversation in the provider's format. Claude's own turns are replayed exactly as received."""
    out: list[dict] = []
    rows = _fold_agent_turns(rows)
    for r in rows:
        c = json.loads(r["content"])
        if r["role"] == "user":
            out.append({"role": "user", "content": user_content(c, kind, provider)})
        elif r["role"] == "assistant":
            if kind == "anthropic":
                if r["format"] == "anthropic":
                    blocks = c
                else:
                    text = _cut_text(c) if c.get("cut") else c.get("text")
                    blocks = ([{"type": "text", "text": text}] if text else []) + [
                        {"type": "tool_use", "id": _tid(t["id"]), "name": t["name"], "input": t.get("args") or {}}
                        for t in c.get("tool_calls", [])]
                if blocks:
                    out.append({"role": "assistant", "content": blocks})
            else:
                if r["format"] == "anthropic":
                    text = "".join(b.get("text", "") for b in c if b.get("type") == "text")
                    calls = [{"id": b["id"], "name": b["name"], "args": b.get("input") or {}} for b in c if b.get("type") == "tool_use"]
                else:
                    text, calls = (_cut_text(c) if c.get("cut") else c.get("text", "")), c.get("tool_calls", [])
                msg: dict = {"role": "assistant", "content": text or None}
                if calls:
                    msg["tool_calls"] = [{"id": t["id"], "type": "function",
                                          "function": {"name": t["name"], "arguments": json.dumps(t.get("args") or {})}} for t in calls]
                if text or calls:
                    out.append(msg)
        elif r["role"] == "tool":
            if kind == "anthropic":
                out.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": _tid(x["tool_call_id"]), "content": x["content"], "is_error": x["is_error"]}
                    for x in c["results"]]})
            else:
                out += [{"role": "tool", "tool_call_id": x["tool_call_id"], "content": x["content"]} for x in c["results"]]
    if out and out[-1]["role"] == "assistant":  # e.g. continuing after another model stopped: never a prefill
        last = json.loads(rows[-1]["content"]) if rows and rows[-1]["role"] == "assistant" else None
        if isinstance(last, dict) and last.get("cut"):
            out.append({"role": "user", "content": CARRY_ON_CUT.format(why=last["cut"])})
        else:
            out.append({"role": "user", "content": "(The previous model stopped here. Carry on with the task from this point.)"})
    return out


def _save(con, chat_id: str, role: str, fmt: str, content, provider: str = "", model: str = "", usage: dict | None = None) -> int:
    mid = con.execute("INSERT INTO chat_messages(chat_id, role, format, content, provider, model, usage, created) VALUES(?,?,?,?,?,?,?,?)",
                      (chat_id, role, fmt, json.dumps(content, ensure_ascii=False), provider, model,
                       json.dumps(usage) if usage else None, store.now())).lastrowid
    con.execute("UPDATE chats SET updated=? WHERE id=?", (store.now(), chat_id))
    return mid


async def _fit(run: Run, chat_id: str, kind: str, provider: str, model: str, system0: str, tools: list,
               win: int, src: str, ratio: float, force: str = "") -> tuple[list, str, int]:
    """The messages and system prompt to send to a non-Claude model, compacted to fit its window if needed."""
    def load():
        with db() as con:
            rows = conversation_rows(con, chat_id)
            return rows, context.latest_summary(con, chat_id)

    def build(rows, summary):
        sysm = context.system_with_summary(system0, summary)
        msgs = context.lead_in(history(rows, kind, provider))
        return msgs, sysm, context.estimate(sysm, msgs, tools, ratio)

    rows, summary = load()
    kept = context.after_summary(rows, summary)
    msgs, sysm, used = build(kept, summary)
    limit = win - context.reply_reserve(win)
    if force or used > limit * context.COMPACT_AT:
        kept = context.trimmed(kept)
        msgs, sysm, used = build(kept, summary)
        if force or used > limit * context.COMPACT_AT:
            reason = force or f"{used:,} of {win:,} tokens in use"
            if await context.compact(chat_id, provider, model, win, run.emit, reason):
                rows, summary = load()
                kept = context.trimmed(context.after_summary(rows, summary))
                msgs, sysm, used = build(kept, summary)
        if used > limit:  # still too big: the newest results are huge; cut everything hard
            kept = context.trimmed(kept, keep=1, chars=800)
            msgs, sysm, used = build(kept, summary)
    fixed = context.estimate(sysm, [], tools, ratio)
    if fixed > limit * 0.6 and not run.warned_fixed:
        run.warned_fixed = True
        await run.emit({"type": "notice", "text": f"The instructions and tool descriptions alone take about {fixed:,} of this model's "
                        f"{win:,} tokens. Turning off tool sources this chat doesn't need leaves more room."})
    await run.emit({"type": "context", "used": used, "limit": win, "source": src})
    with db() as con:
        con.execute("UPDATE chats SET ctx_used=?, ctx_limit=? WHERE id=?", (used, win, chat_id))
    return msgs, sysm, used


async def run_chat(run: Run) -> None:
    chat_id = run.chat_id
    pending: list = []
    partial_ok = False
    try:
        with db() as con:
            chat = dict(con.execute("SELECT * FROM chats WHERE id=?", (chat_id,)).fetchone())
        provider, model = chat["provider"], chat["model"]
        kind = PROVIDERS[provider]["kind"]
        actor = f"chat {chat_id[:8]} ({model})"
        slug = store.slug(chat["project"])
        sources = json.loads(chat["tools"])
        if kind == "claude-code":
            await run.emit({"type": "start", "model": model, "provider": provider})
            await team.lead_turn(run, chat)
            return
        local = bool(PROVIDERS[provider].get("local"))
        # "Tools through helpers": a local lead keeps only the helper tools; helpers run this chat's sources for it.
        lean = local and toolbridge.VIA_HELPERS in sources and not chat.get("parent")
        lab = toolbridge.set_up(s for s in sources if s not in (team.SOURCE, toolbridge.VIA_HELPERS))
        tools, problems = ([], []) if lean else await toolbridge.gather_tools(lab)
        helpers: list[str] = []
        pinned = ""
        if lean:
            helpers = await team.tool_helpers()
            pinned, problem = team.pinned_helper(chat, helpers)
            if problem:  # the user's pick isn't ready: no hand-offs, never quietly another helper
                problems.append("Tools through helpers: " + problem)
                pinned, helpers = "", []
            elif helpers:
                tools.append(team.tool_def(helpers, lab, lean=True, pinned=pinned))
            else:
                problems.append("Tools through helpers: no helper is ready (sign Claude Code in, or add an API key under "
                                "Models & keys)")
        elif team.SOURCE in sources and not local and not chat.get("parent"):
            helpers = await team.helper_models()
            pinned, problem = team.pinned_helper(chat, helpers)
            if problem:  # the user's pick isn't ready: no hand-offs, never quietly another helper
                problems.append("Helpers: " + problem)
                pinned, helpers = "", []
            elif helpers:
                tools.append(team.tool_def(helpers, lab, pinned=pinned))
            else:
                problems.append("Helpers: no local model is available (start Jan or Ollama)")
        quick: list[str] = []
        if (team.SOURCE in sources or lean) and not chat.get("parent"):
            quick = await team.quick_models()  # quick questions to API models: made for local leads, open to any
            if quick:
                tools.append(team.ask_def(quick, lean=lean))
        fit_notice = ""
        if local and not lean and not chat.get("parent"):
            # A small window that can't hold every source's tool descriptions would fail at every request: keep what
            # fits (FIT_ORDER) and say what's off. The chat's own list changes too, so its tool chips show it.
            fit_win, _ = await context.window(provider, model)
            fitted = fit_sources(chat["system"] + build_note(lab), tools, lab, fit_win)
            if fitted != lab:
                off = [s for s in lab if s not in fitted]
                tools = [t for t in tools if _tool_source(t) not in off]
                lab = fitted
                with db() as con:
                    con.execute("UPDATE chats SET tools=? WHERE id=?", (json.dumps([s for s in sources if s not in off]), chat_id))
                fit_notice = (f"{model}'s context window ({fit_win:,} tokens) can't hold every tool source's descriptions, "
                              f"so this chat turned off: {', '.join(off)}. Turn them back on in the chat's tools with a "
                              "model that has a bigger window (Local models page).")
        system0 = chat["system"] + build_note(lab, lean=lean) + (team.LEAN_NOTE if lean else "")
        if lean and pinned:
            await run.emit({"type": "notice", "text": "Tools through helpers: this model plans and hands the tool work to "
                            f"{team.helper_label(pinned)}, the helper you picked."})
        elif lean:
            await run.emit({"type": "notice", "text": "Tools through helpers: this model plans and hands the tool work to "
                            "helpers (" + ", ".join(h.split(":", 1)[1] for h in helpers[:3]) + ("..." if len(helpers) > 3 else "")
                            + ")." if helpers else "Tools through helpers is on, but no helper is ready."})
        by_name = {t["name"]: t for t in tools}
        declined_run = False
        for p in problems:
            await run.emit({"type": "notice", "text": f"Tools unavailable: {p}"})
        if fit_notice:
            await run.emit({"type": "notice", "text": fit_notice})
        await run.emit({"type": "start", "model": model, "provider": provider})
        win, src = (await context.window(provider, model)) if kind != "anthropic" else (0, "")
        ratio, used, force = 1.0, 0, ""
        overflows = loops = repeat_steps = cuts = 0
        partial_ok = kind != "anthropic"  # a Stop keeps the unsaved part of the step (Claude's own turns stay raw)
        nudge, extra = "", None
        seen: dict[str, int] = {}
        for step in range(run.max_steps):
            await run.emit({"type": "step", "n": step + 1})
            try:
                if kind == "anthropic":
                    with db() as con:
                        rows = conversation_rows(con, chat_id)
                    turn = await providers.stream_anthropic(model, system0, history(rows, kind, provider), tools,
                                                            chat["effort"] or "", run.emit)
                else:
                    msgs, system, used = await _fit(run, chat_id, kind, provider, model, system0, tools, win, src, ratio, force)
                    force = ""
                    if nudge:
                        msgs = msgs + [{"role": "user", "content": nudge}]
                    turn = await providers.stream_openai(provider, model, system, msgs, tools, run.emit, extra=extra,
                                                         effort=chat["effort"] or "")
                    if (turn.usage or {}).get("input"):  # calibrate the estimate against the real count
                        raw = context.estimate(system, msgs, tools)
                        ratio = max(0.5, min(1.6, turn.usage["input"] / max(raw, 1)))
            except providers.ContextOverflow as e:
                if kind == "anthropic" or overflows >= 2:
                    if local:
                        raise providers.ProviderError(
                            f"{e} Turn off tool sources this chat doesn't need, or use a model with a bigger context window "
                            "(Local models page). With little free memory, the model may also get less room than it's set "
                            "to: closing other programs helps.") from e
                    raise
                overflows += 1
                new = e.n_ctx or int(max(used, 2048) * 0.85)
                if new < win:
                    win, src = new, "learned from the model's error"
                    context.learn(provider, model, new, src)
                await run.emit({"type": "notice", "text": f"{model} said the conversation is too long for it "
                                f"({win:,} tokens); compacting and trying again."})
                force = "the model said the conversation was too long"
                continue
            except providers.LoopDetected as e:
                await run.emit({"type": "discard"})
                if loops >= 1:
                    with db() as con:
                        _save(con, chat_id, "event", "neutral", {"kind": "loop", "text": f"Stopped: {model} {e.reason} again, "
                              "even after a retry. Send a message to steer it, or switch to another model."})
                    await run.emit({"type": "notice", "text": f"Stopped: {model} {e.reason} again."})
                    break
                loops += 1
                nudge = NUDGE.format(reason=e.reason)
                if PROVIDERS[provider].get("local"):
                    extra = ANTI_LOOP
                await run.emit({"type": "notice", "text": f"{model} {e.reason}: cut it off and retrying once with a nudge"
                                f"{' and anti-repetition sampling' if extra else ''}."})
                continue
            except providers.StreamCut as e:
                cuts += 1
                part = e.turn.content
                kept = bool((part.get("text") or "").strip() or (part.get("reasoning") or "").strip())
                again = kept and cuts <= CUT_RETRIES  # with nothing to carry on from, the same request would just be cut again
                note = str(e) + (" The console passed what it had done back to it and let it carry on." if again else
                                 " Send a message to carry on (it gets the end of its thinking back), or switch to a faster model.")
                with db() as con:
                    if kept:
                        _save(con, chat_id, "assistant", "neutral", part, provider, model, e.turn.usage)
                    _save(con, chat_id, "event", "neutral", {"kind": "cut", "text": note})
                await run.emit({"type": "saved", "usage": e.turn.usage, "stop": "cut"})
                await run.emit({"type": "notice", "text": f"Reply cut off ({e.why})" + (": carrying on from where it got to."
                                                                                       if again else ".")})
                nudge = ""
                if not again:
                    break
                continue
            nudge = ""
            if not turn.refusal:  # a refused reply is incomplete: Anthropic says to discard it (the flag below records it)
                with db() as con:
                    _save(con, chat_id, "assistant", turn.format, turn.content, provider, turn.model or model, turn.usage)
            await run.emit({"type": "saved", "usage": turn.usage, "stop": turn.stop_reason})
            reply_text = (turn.content.get("text") if isinstance(turn.content, dict) else
                          "".join(b.get("text", "") for b in turn.content if isinstance(b, dict) and b.get("type") == "text")) or ""
            if declined_in_text(reply_text):
                declined_run = True
            if not turn.refusal and not turn.tool_calls and declined_in_text(reply_text):
                turn.refusal = {"category": "in its reply", "explanation": ""}
            if turn.refusal:
                cat = turn.refusal.get("category") or "refusal"
                note = {"kind": "refusal", "category": cat, "text": turn.refusal.get("explanation") or "",
                        "why": DECLINE_WHY.get(cat, "The model declined; it gave no category."), "model": model,
                        "soft": cat == "in its reply"}
                if not note["soft"] and (partial := flagged_partial(turn.content)):
                    note["partial"] = partial
                with db() as con:
                    _save(con, chat_id, "event", "neutral", note, provider, model)
                    store.event(con, actor, "chat", f"{model} declined a request (category: {note['category']})", note, proj=chat["project"])
                await run.emit({"type": "refusal", **note})
                break
            if not turn.tool_calls:
                if turn.stop_reason == "max_tokens" and kind != "anthropic":
                    await run.emit({"type": "notice", "text": "The reply was cut off by the model's length limit. Send "
                                    "\"continue\" to carry on (the chat is compacted first if it needs room)."})
                break
            if turn.stop_reason == "max_tokens":
                pending = turn.tool_calls
                raise ProviderError("The reply hit the output limit in the middle of a tool call; the call was not run.")
            pending = turn.tool_calls

            repeats = 0

            async def execute(tc):
                nonlocal repeats
                t0 = time.time()

                async def refuse(text):  # not run: still end the step on the page, or it shows "running" until reloaded
                    await run.emit({"type": "tool_end", "id": tc.id, "name": tc.name, "error": True, "ms": 0, "preview": text[:4000],
                                    **({"raw": tc.raw[-4000:]} if getattr(tc, "raw", "") else {})})
                    return tc, text, True, 0

                tool = by_name.get(tc.name)
                if not tool:
                    return await refuse(f"Error: no tool named {tc.name}")
                key = tc.name + json.dumps(tc.args, sort_keys=True, default=str)
                seen[key] = seen.get(key, 0) + 1
                if seen[key] > 2:
                    repeats += 1
                    return await refuse(f"Not run: you already ran {tc.name} with exactly this input twice in this turn; the results "
                                        "are above. Don't repeat it: change the input, try something else, or give your answer.")
                err = tc.parse_error or toolbridge.validate(tool, tc.args)
                if err:
                    hint = (" (a long file in one call is easy to garble: write it in parts, the first with workbench__write_file, "
                            "the rest with append=true)" if tc.parse_error and tc.name.startswith("workbench__") else "")
                    return await refuse(f"Error: {err}{hint}. Nothing was run; call the tool again with valid input.")
                await run.emit({"type": "tool_start", "id": tc.id, "name": tc.name, "args": tc.args})
                if tool.get("internal") and tc.name in (team.TOOL, team.ASK_TOOL):
                    if declined_run or run.flagged:
                        with db() as con:
                            after = "a helper was flagged" if run.flagged and not declined_run else "it declined"
                            note = {"kind": "refusal", "category": "in its reply", "model": model, "soft": True,
                                    "why": DECLINE_WHY["in its reply"],
                                    "text": f"After {after}, it tried to send helpers more work; that was blocked. A declined "
                                            "or flagged step is never passed to another model: it's your call."}
                            _save(con, chat_id, "event", "neutral", note, provider, model)
                            store.event(con, actor, "chat", f"{model}: after {after}, a hand-off to helpers was blocked",
                                        note, proj=chat["project"])
                        text, is_error = ("Not run: a step was declined or flagged in this turn, and such a step is never "
                                          "handed to a helper. It's flagged to the user, who decides."), True
                    elif tc.name == team.ASK_TOOL:
                        text, is_error = await team.run_quick(chat, tc.args, run, quick)
                    else:
                        text, is_error = await team.run_helper(chat, tc.args, run, helpers)
                else:
                    text, is_error = await toolbridge.call(tool, tc.args, chat_id, actor, slug)
                ms = int((time.time() - t0) * 1000)
                await run.emit({"type": "tool_end", "id": tc.id, "name": tc.name, "error": is_error, "ms": ms,
                                "preview": text[:4000]})
                return tc, text, is_error, ms

            done = await asyncio.gather(*(execute(tc) for tc in turn.tool_calls))
            results = [{"tool_call_id": tc.id, "name": tc.name, "content": _tool_results_text(text), "is_error": is_error, "ms": ms}
                       for tc, text, is_error, ms in done]
            with db() as con:
                _save(con, chat_id, "tool", "neutral", {"results": results})
            pending = []
            repeat_steps = repeat_steps + 1 if repeats == len(turn.tool_calls) else 0
            if repeat_steps >= 2:
                with db() as con:
                    _save(con, chat_id, "event", "neutral", {"kind": "loop", "text": f"Stopped: {model} kept asking for the same "
                          "tool call with the same input. Send a message to steer it, or switch to another model."})
                await run.emit({"type": "notice", "text": f"Stopped: {model} kept repeating the same tool call."})
                break
        else:
            with db() as con:
                _save(con, chat_id, "event", "neutral", {"kind": "limit", "text": f"Stopped after {run.max_steps} steps. Send a message to continue."})
            await run.emit({"type": "notice", "text": f"Stopped after {run.max_steps} steps."})
    except asyncio.CancelledError:
        _close_pending(chat_id, pending, "Stopped by the user before this tool ran.")
        part = _partial_step(run) if partial_ok else None
        with db() as con:
            if part:  # what it had thought and written so far: shown after a reload, and the next turn gets it back
                _save(con, chat_id, "assistant", "neutral", part, provider, model)
            _save(con, chat_id, "event", "neutral", {"kind": "stopped", "text": "Stopped by you."})
        await run.emit({"type": "stopped"})
    except (ProviderError, toolbridge.ToolError) as e:
        _close_pending(chat_id, pending, "Not run: the turn ended with an error.")
        with db() as con:
            _save(con, chat_id, "event", "neutral", {"kind": "error", "text": str(e)})
        await run.emit({"type": "error", "text": str(e)})
    except Exception as e:  # keep the chat usable whatever happened
        _close_pending(chat_id, pending, "Not run: the turn ended with an error.")
        with db() as con:
            _save(con, chat_id, "event", "neutral", {"kind": "error", "text": f"{type(e).__name__}: {e}"})
        await run.emit({"type": "error", "text": f"{type(e).__name__}: {e}"})
    finally:
        run.done = True
        try:
            with db() as con:
                chat_row = con.execute("SELECT project, model FROM chats WHERE id=?", (chat_id,)).fetchone()
                n_tools = sum(1 for e in run.events if e["type"] == "tool_end")
                n_steps = sum(1 for e in run.events if e["type"] == "saved")
                store.event(con, f"chat {chat_id[:8]} ({chat_row['model']})", "chat",
                            f"Answered in {n_steps} step{'s' if n_steps != 1 else ''} with {n_tools} tool call{'s' if n_tools != 1 else ''}",
                            {"chat_id": chat_id}, proj=chat_row["project"])
        except Exception:
            pass
        await run.emit({"type": "done"})


def _close_pending(chat_id: str, pending: list, why: str) -> None:
    """Every tool call needs a result, or the next request is invalid."""
    if not pending:
        return
    with db() as con:
        last = con.execute("SELECT role FROM chat_messages WHERE chat_id=? AND role IN ('assistant','tool') AND gone IS NULL "
                           "ORDER BY id DESC LIMIT 1",
                           (chat_id,)).fetchone()
        if last and last["role"] == "assistant":
            _save(con, chat_id, "tool", "neutral", {"results": [
                {"tool_call_id": tc.id, "name": tc.name, "content": why, "is_error": True, "ms": 0} for tc in pending]})


# --- API -----------------------------------------------------------------------------------------------


def err(msg: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": msg}, status)


# Sign-ins for the coding agents (not chat providers): shown on Models & keys.
AGENT_KEYS = {"claude-code": {"label": "Claude Code (subscription sign-in token)",
                              "hint": "In a terminal on this PC run: docker exec -it -u agent scopelab-agents "
                                      "/opt/agents/claude-token.sh, sign in with your Claude account, and paste the token "
                                      "here. Without it, Claude Code uses your Anthropic API key above."}}


async def providers_list(request: Request):
    saved = keys.summary()
    out = []
    for pid, p in PROVIDERS.items():
        out.append({"id": pid, "label": p["label"], "kind": p["kind"], "needs_key": p["needs_key"], "local": p.get("local", False),
                    "key_url": p.get("key_url", ""), "has_key": pid in saved, "last4": saved.get(pid, {}).get("last4"),
                    "updated": saved.get(pid, {}).get("updated"),
                    "usable": (bool(team.agent_creds("claude-code")[0]) if p["kind"] == "claude-code"
                               else pid in saved or not p["needs_key"])})
    status = await team.agents_status(fresh=True)
    agents = {"running": bool(status), "claude_code": (status or {}).get("claude_code"), "gemini_cli": (status or {}).get("gemini_cli"),
              "antigravity": (status or {}).get("antigravity"),
              "antigravity_signed_in": bool((status or {}).get("antigravity_signed_in")), "has_google_key": "google" in saved,
              "has_anthropic_key": "anthropic" in saved,
              "keys": [{"id": k, **v, "has_key": k in saved, "last4": saved.get(k, {}).get("last4"),
                        "updated": saved.get(k, {}).get("updated")} for k, v in AGENT_KEYS.items()]}
    return JSONResponse({"providers": out, "efforts": EFFORTS, "agents": agents})


async def provider_key_set(request: Request):
    pid = request.path_params["pid"]
    if pid not in PROVIDERS and pid not in AGENT_KEYS:
        return err("Unknown provider.", 404)
    body = await request.json()
    secret = str(body.get("key", "")).strip()
    if len(secret) < 8:
        return err("That doesn't look like an API key.")
    try:
        last4 = keys.set_key(pid, secret)
    except RuntimeError as e:
        return err(str(e), 500)
    providers._model_cache.pop(pid, None)
    with store.db() as con:
        label = PROVIDERS[pid]["label"] if pid in PROVIDERS else AGENT_KEYS[pid]["label"]
        store.event(con, ACTOR, "settings", f"Saved the {label} key (ends {last4})")
    return JSONResponse({"ok": True, "last4": last4})


async def provider_key_delete(request: Request):
    pid = request.path_params["pid"]
    removed = keys.delete_key(pid)
    providers._model_cache.pop(pid, None)
    if removed:
        with store.db() as con:
            store.event(con, ACTOR, "settings", f"Removed the {PROVIDERS.get(pid, {}).get('label', pid)} key")
    return JSONResponse({"ok": removed})


async def models_list(request: Request):
    pid = request.query_params.get("provider", "")
    if pid not in PROVIDERS:
        return err("Unknown provider.", 404)
    try:
        ids = await providers.list_models(pid, refresh=request.query_params.get("refresh") == "1")
    except ProviderError as e:
        fallback = PROVIDERS[pid].get("default_models", [])
        return JSONResponse({"models": fallback, "error": str(e)})
    return JSONResponse({"models": ids})


async def chats_list(request: Request):
    with db() as con:
        p = store.project(con)
        rows = store.rows(con.execute("SELECT id, title, provider, model, created, updated, grp, parent FROM chats WHERE project=? ORDER BY updated DESC", (p,)))
    for r in rows:
        r["running"] = bool(RUNS.get(r["id"]) and not RUNS[r["id"]].done)
    return JSONResponse({"project": p, "chats": rows})


def _check_settings(b: dict) -> tuple[str, str, str, list[str]]:
    provider = str(b.get("provider", ""))
    if provider not in PROVIDERS:
        raise ValueError("Pick a provider.")
    model = str(b.get("model", "")).strip()
    if not model:
        raise ValueError("Pick a model.")
    effort = str(b.get("effort") or "")
    if effort and effort not in EFFORTS:
        raise ValueError("Unknown effort level.")
    tools = [t for t in (b.get("tools") or toolbridge.set_up(toolbridge.DEFAULT_SOURCES)) if t in toolbridge.ALL_SOURCES]
    return provider, model, effort, tools


def _create(con, provider: str, model: str, effort: str, tools: list[str], grp: str | None = None) -> str:
    cid = uuid.uuid4().hex
    p = store.project(con)
    desc = con.execute("SELECT description FROM projects WHERE name=?", (p,)).fetchone()
    t = store.now()
    con.execute("INSERT INTO chats(id, project, title, provider, model, effort, tools, system, created, updated, grp) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (cid, p, "New chat", provider, model, effort, json.dumps(tools), _system_prompt(p, desc["description"] if desc else ""), t, t, grp))
    store.event(con, ACTOR, "chat", f"Started a chat with {model}" + (" (side by side)" if grp else ""), {"chat_id": cid, "group": grp}, proj=p)
    return cid


async def chat_create(request: Request):
    b = await request.json()
    try:
        provider, model, effort, tools = _check_settings(b)
    except ValueError as e:
        return err(str(e))
    with db() as con:
        cid = _create(con, provider, model, effort, tools)
    return JSONResponse({"id": cid})


def _check_ready(provider: str) -> None:
    p = PROVIDERS.get(provider)
    if p and p["needs_key"] and not keys.get_key(provider):
        raise ValueError(f"No {p['label']} key saved yet. Add it under Models & keys.")
    if provider == "claude-code" and not team.agent_creds("claude-code")[0]:
        raise ValueError("Claude Code has no sign-in yet: save your Claude Code token under Models & keys.")


def _start(con, cid: str, text: str, file_ids: list) -> str:
    """Save the user's message (with attachments) and start the model working. Raises ValueError to refuse."""
    if (run := RUNS.get(cid)) and not run.done:
        raise ValueError("This chat is still working. Stop it or wait.")
    chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
    if not chat:
        raise ValueError("No such chat.")
    if chat["provider"] == "agent":
        raise ValueError("This is the record of an agent's sub-task. Continue in the lead chat it belongs to.")
    _check_ready(chat["provider"])
    atts = describe_attachments(con, file_ids or [], chat["project"])
    content = {"text": text, **({"attachments": atts} if atts else {})}
    _save(con, cid, "user", "neutral", content)
    names = f" (attached: {', '.join(a['name'] for a in atts)})" if atts else ""
    store.event(con, ACTOR, "chat", f"Asked {chat['model']}: {re.sub(r'\s+', ' ', text)[:240]}{names}",
                {"chat_id": cid, "attachments": [{"name": a["name"], "sha256": a["sha256"]} for a in atts]}, proj=chat["project"])
    if chat["title"] in ("New chat", "", None):
        con.execute("UPDATE chats SET title=? WHERE id=?", (re.sub(r"\s+", " ", text)[:80], cid))
    run = Run(cid)
    RUNS[cid] = run
    run.task = asyncio.create_task(run_chat(run))
    return run.id


async def compare_create(request: Request):
    """One question to several models at once, each in its own chat, shown side by side."""
    b = await request.json()
    text = str(b.get("text", "")).strip()
    members = b.get("members") or []
    if not text:
        return err("Write a message first.")
    if not 2 <= len(members) <= 4:
        return err("Pick two to four models.")
    grp = uuid.uuid4().hex[:12]
    ids = []
    with db() as con:
        try:
            checked = [_check_settings({**m, "tools": b.get("tools")}) for m in members]
            for provider, model, effort, tools in checked:
                pp = PROVIDERS[provider]
                if pp["needs_key"] and not keys.get_key(provider):
                    raise ValueError(f"No {pp['label']} key saved yet.")
            for provider, model, effort, tools in checked:
                ids.append(_create(con, provider, model, effort, tools, grp))
            for cid in ids:
                _start(con, cid, text, b.get("attachments") or [])
        except ValueError as e:
            return err(str(e))
    return JSONResponse({"group": grp, "chats": ids})


async def group_send(request: Request):
    grp = request.path_params["grp"]
    b = await request.json()
    text = str(b.get("text", "")).strip()
    if not text:
        return err("Write a message first.")
    with db() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM chats WHERE grp=? ORDER BY created", (grp,))]
        if not ids:
            return err("No such comparison.", 404)
        busy = [cid for cid in ids if RUNS.get(cid) and not RUNS[cid].done]
        if busy:
            return err("Some of these chats are still working. Stop them or wait.", 409)
        try:
            for cid in ids:
                _start(con, cid, text, b.get("attachments") or [])
        except ValueError as e:
            return err(str(e))
    return JSONResponse({"chats": ids})


async def chat_get(request: Request):
    cid = request.path_params["cid"]
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
        if not chat:
            return err("No such chat.", 404)
        msgs = store.rows(con.execute("SELECT * FROM chat_messages WHERE chat_id=? ORDER BY id", (cid,)))
    for m in msgs:
        m["content"] = json.loads(m["content"])
        m["usage"] = json.loads(m["usage"]) if m["usage"] else None
    c = dict(chat)
    c["tools"] = json.loads(c["tools"])
    run = RUNS.get(cid)
    c["running"] = bool(run and not run.done)
    return JSONResponse({"chat": c, "messages": msgs})


async def chat_settings(request: Request):
    cid = request.path_params["cid"]
    b = await request.json()
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
        if not chat:
            return err("No such chat.", 404)
        merged = {"provider": chat["provider"], "model": chat["model"], "effort": chat["effort"], "tools": json.loads(chat["tools"]), **b}
        try:
            provider, model, effort, tools = _check_settings(merged)
        except ValueError as e:
            return err(str(e))
        helper = str(b["helper"] if "helper" in b else (chat["helper"] or "")).strip()
        if not team.valid_helper(helper):
            return err("Unknown helper.")
        mode = team.helper_mode(provider, tools)
        unfit = ""
        if not team.helper_fits(helper, mode):
            if "helper" in b:
                return err(f"{team.helper_label(helper)} can't be the helper for this model.")
            unfit, helper = helper, ""  # the lead changed: say so in the chat, don't keep a pick that can't work
        title = str(b.get("title") or chat["title"])[:120]
        con.execute("UPDATE chats SET provider=?, model=?, effort=?, tools=?, title=?, helper=?, updated=? WHERE id=?",
                    (provider, model, effort, json.dumps(tools), title, helper, store.now(), cid))
        if model != chat["model"]:
            _save(con, cid, "event", "neutral", {"kind": "model", "text": f"Switched to {model}"}, provider, model)
        if helper != (chat["helper"] or ""):
            said = (f"Helper for this chat: {team.helper_label(helper)}. Every hand-off goes to it." if helper else
                    "Helper for this chat: the model picks"
                    + (f" ({team.helper_label(unfit)} can't help {model})." if unfit else "."))
            _save(con, cid, "event", "neutral", {"kind": "model", "text": said}, provider, model)
            store.event(con, ACTOR, "chat", said, {"chat_id": cid, "helper": helper}, proj=chat["project"])
    return JSONResponse({"ok": True})


async def chat_helpers(request: Request):
    """The chat's Helper menu: the helpers ready now for this chat's kind of lead, the user's pick, and the default."""
    cid = request.path_params["cid"]
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
    if not chat:
        return err("No such chat.", 404)
    mode = team.helper_mode(chat["provider"], json.loads(chat["tools"]))
    if not mode:
        return JSONResponse({"choices": [], "helper": chat["helper"] or "", "default": "", "default_label": ""})
    bases = await (team.tool_helpers() if mode == "lean" else team.helper_models())
    choices = team.helper_choices(bases)
    picked = chat["helper"] or ""
    if picked and picked not in {c["id"] for c in choices}:
        choices.append({"id": picked, "label": team.helper_label(picked) + " (not ready)", "kind": "missing"})
    default = team.default_helper(bases)
    return JSONResponse({"choices": choices, "helper": picked, "default": default,
                         "default_label": team.helper_label(default) if default else ""})


async def chat_edit(request: Request):
    """Edit one of the user's earlier messages and send it again (or send it again as it was). The messages from there
    on stay in the chat, folded, as a record, and no model sees them again. Claude Code as the lead starts a new session
    (its old one holds the replaced turns); the chat so far goes to it as background."""
    cid = request.path_params["cid"]
    b = await request.json()
    text = str(b.get("text", "")).strip()
    try:
        mid = int(b.get("message_id"))
    except (TypeError, ValueError):
        return err("Pick the message to edit.")
    if not text:
        return err("Write a message first.")
    if (run := RUNS.get(cid)) and not run.done:
        return err("This chat is still working. Stop it or wait.", 409)
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
        if not chat:
            return err("No such chat.", 404)
        if chat["provider"] == "agent":
            return err("This is the record of an agent's sub-task. Continue in the lead chat it belongs to.")
        row = con.execute("SELECT * FROM chat_messages WHERE id=? AND chat_id=? AND role='user' AND gone IS NULL",
                          (mid, cid)).fetchone()
        if not row:
            return err("That message can't be edited: it isn't one of yours in this chat, or it was replaced already.", 404)
        try:
            _check_ready(chat["provider"])
        except ValueError as e:
            return err(str(e))
        old = json.loads(row["content"])
        files = [a["file_id"] for a in old.get("attachments") or [] if a.get("file_id")]
        n = con.execute("UPDATE chat_messages SET gone=? WHERE chat_id=? AND id>=? AND gone IS NULL",
                        (store.now(), cid, mid)).rowcount
        con.execute("UPDATE chats SET agent_session=NULL, agent_upto=NULL WHERE id=?", (cid,))
        what = "Sent an earlier message again" if text == str(old.get("text") or "").strip() else "Edited an earlier message and sent it"
        short = re.sub(r"\s+", " ", text)[:200]
        store.event(con, ACTOR, "chat", f"{what} ({n} message{'s' if n != 1 else ''} from there on folded away, kept as a "
                    f"record): {short}", {"chat_id": cid, "message_id": mid, "folded": n}, proj=chat["project"])
        try:
            run_id = _start(con, cid, text, files)
        except ValueError as e:
            return err(str(e))
    return JSONResponse({"run": run_id})


async def chat_send(request: Request):
    cid = request.path_params["cid"]
    b = await request.json()
    text = str(b.get("text", "")).strip()
    if not text:
        return err("Write a message first.")
    with db() as con:
        try:
            run_id = _start(con, cid, text, b.get("attachments") or [])
        except ValueError as e:
            return err(str(e), 409 if "still working" in str(e) else 400)
    return JSONResponse({"run": run_id})


async def chat_retry(request: Request):
    """After a flag: the user picked another model. Switch the chat to it and carry on from the last message (the
    flagged reply was discarded). Only ever on the user's click; nothing switches by itself."""
    cid = request.path_params["cid"]
    b = await request.json()
    if (run := RUNS.get(cid)) and not run.done:
        return err("This chat is still working. Stop it or wait.", 409)
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
        if not chat:
            return err("No such chat.", 404)
        if chat["provider"] == "agent":
            return err("This is the record of an agent's sub-task. Continue in the lead chat it belongs to.")
        merged = {"provider": chat["provider"], "model": chat["model"], "effort": chat["effort"], "tools": json.loads(chat["tools"]),
                  **{k: b[k] for k in ("provider", "model", "effort") if k in b}}
        try:
            provider, model, effort, tools = _check_settings(merged)
            _check_ready(provider)
        except ValueError as e:
            return err(str(e))
        last = con.execute("SELECT role FROM chat_messages WHERE chat_id=? AND role IN ('user','assistant','tool') AND gone IS NULL "
                           "ORDER BY id DESC LIMIT 1",
                           (cid,)).fetchone()
        if not last:
            return err("There's nothing to continue yet: send a message.")
        if provider != chat["provider"]:
            effort = effort if PROVIDERS[provider]["kind"] == "anthropic" else ""
        con.execute("UPDATE chats SET provider=?, model=?, effort=?, updated=? WHERE id=?", (provider, model, effort, store.now(), cid))
        _save(con, cid, "event", "neutral", {"kind": "model", "text": f"You chose to continue with {model} "
                                             f"({PROVIDERS[provider]['label']}) after {chat['model']} ({PROVIDERS.get(chat['provider'], {}).get('label', chat['provider'])}) "
                                             "was flagged."}, provider, model)
        store.event(con, ACTOR, "chat", f"Chose to continue with {model} after {chat['model']} was flagged",
                    {"chat_id": cid, "from": chat["model"], "to": model}, proj=chat["project"])
    run = Run(cid)
    RUNS[cid] = run
    run.task = asyncio.create_task(run_chat(run))
    return JSONResponse({"run": run.id})


async def _compact_run(run: Run, chat: dict) -> None:
    try:
        provider, model = chat["provider"], chat["model"]
        if PROVIDERS[provider]["kind"] == "anthropic":
            await run.emit({"type": "notice", "text": "Claude chats aren't compacted: Claude's window is 1M tokens."})
            return
        win, _ = await context.window(provider, model)
        if not await context.compact(run.chat_id, provider, model, win, run.emit, "asked for"):
            await run.emit({"type": "notice", "text": "Nothing to compact yet."})
    except Exception as e:
        await run.emit({"type": "error", "text": f"Compacting failed: {e}"})
    finally:
        run.done = True
        await run.emit({"type": "done"})


async def chat_compact(request: Request):
    cid = request.path_params["cid"]
    if (run := RUNS.get(cid)) and not run.done:
        return err("This chat is still working. Stop it or wait.", 409)
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
    if not chat:
        return err("No such chat.", 404)
    run = Run(cid)
    RUNS[cid] = run
    run.task = asyncio.create_task(_compact_run(run, dict(chat)))
    return JSONResponse({"run": run.id})


async def chat_stop(request: Request):
    run = RUNS.get(request.path_params["cid"])
    if not run or run.done:
        return JSONResponse({"ok": False})
    run.task.cancel()
    return JSONResponse({"ok": True})


async def chat_delete(request: Request):
    """Delete a chat on the user's click: its messages and its helper sub-chats go for good. Findings, files and the
    Timeline record stay (a Timeline entry says what was deleted). {"group": true} deletes a side-by-side comparison
    (every chat in it). Refused while any of them is running."""
    cid = request.path_params["cid"]
    try:
        b = await request.json()
    except Exception:
        b = {}
    with db() as con:
        chat = con.execute("SELECT * FROM chats WHERE id=?", (cid,)).fetchone()
        if not chat:
            return err("No such chat.", 404)
        roots = [cid]
        if b.get("group") and chat["grp"]:
            roots = [r["id"] for r in con.execute("SELECT id FROM chats WHERE grp=?", (chat["grp"],))]
        ids, todo = [], list(roots)
        while todo:  # the chats and their helper sub-chats, at any depth
            c = todo.pop()
            if c in ids:
                continue
            ids.append(c)
            todo += [r["id"] for r in con.execute("SELECT id FROM chats WHERE parent=?", (c,))]
        if any((r := RUNS.get(c)) and not r.done for c in ids):
            return err("This chat (or one of its helpers) is still working. Stop it first.", 409)
        marks = ",".join("?" * len(ids))
        n = con.execute(f"SELECT count(*) FROM chat_messages WHERE chat_id IN ({marks})", ids).fetchone()[0]
        con.execute(f"DELETE FROM chat_messages WHERE chat_id IN ({marks})", ids)
        con.execute(f"DELETE FROM chats WHERE id IN ({marks})", ids)
        what = "a side-by-side comparison" if len(roots) > 1 else "a chat"
        extra = f" and {len(ids) - len(roots)} helper sub-chat{'s' if len(ids) - len(roots) != 1 else ''}" if len(ids) > len(roots) else ""
        store.event(con, ACTOR, "chat", f"Deleted {what}{extra}: {chat['title'] or 'untitled'} ({n} messages)",
                    {"chat_ids": ids, "messages": n}, proj=chat["project"])
    for c in ids:
        RUNS.pop(c, None)
    return JSONResponse({"ok": True, "deleted": ids})


async def chat_events(request: Request):
    cid = request.path_params["cid"]
    run = RUNS.get(cid)

    async def gen():
        if not run:
            yield "event: idle\ndata: {}\n\n"
            return
        q: asyncio.Queue = asyncio.Queue()
        # Subscribe and snapshot with no await in between: replayed events and queued ones never overlap.
        run.queues.append(q)
        try:
            for ev in list(run.events):
                yield f"data: {json.dumps(ev)}\n\n"
            if run.done:
                return
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(ev)}\n\n"
                if ev["type"] == "done":
                    return
        finally:
            if q in run.queues:
                run.queues.remove(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
