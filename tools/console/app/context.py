"""Keeping chats inside a model's context window, for every model except Claude.

Local models have small windows (Jan's models: 32K-72K tokens, Ollama 4K by default) and some cloud ones 128K.
Before each step the console estimates how full the window is; past COMPACT_AT it compacts:
  1. tool results older than the newest few are trimmed in what is sent (full outputs stay saved as evidence);
  2. if that is not enough, the older part of the conversation is summarized by the chat's own model, and the
     summary takes its place (a 'compacted' event in the chat; the messages themselves stay for you to read).
If a provider still says the request is too long, the console learns the real limit, compacts harder and retries.
Claude chats are left alone: their window is 1M tokens and their turns must be replayed unchanged.

The window comes from: a limit learned from an overflow error, Jan's own settings (router.preset.ini: the model's
ctx-size, or the global fit-ctx for models Jan sizes itself), Ollama's running model, OpenRouter's model list,
or a default per provider.
"""

from __future__ import annotations

import configparser
import json
import os
import pathlib
import time

import httpx2 as httpx

import store
from providers import PROVIDERS

JAN_DIR = pathlib.Path(os.environ.get("SCOPELAB_JAN_DIR", "/run/seclab/jan"))
COMPACT_AT = 0.75        # compact when the estimate passes this share of the window
KEEP_RECENT = 0.30       # after a summary, keep about this share of the window word for word
REPLY_RESERVE = 4096     # tokens kept free for the reply (less in a small window: reply_reserve)
TRIM_KEEP = 3            # the newest tool-result messages are never trimmed
TRIM_CHARS = 1500
CHARS_PER_TOKEN = 3.2    # deliberately low (overestimates tokens): JSON, code and tool output tokenize densely
CLOUD_DEFAULT = {"google": 1_000_000, "openai": 400_000, "xai": 256_000, "deepseek": 128_000, "mistral": 128_000,
                 "groq": 128_000, "openrouter": 128_000}

SCHEMA = """
CREATE TABLE IF NOT EXISTS model_limits(provider TEXT NOT NULL, model TEXT NOT NULL, ctx INTEGER NOT NULL,
  source TEXT, updated REAL NOT NULL, PRIMARY KEY(provider, model));
"""

SUMMARIZER = """You compact a security-research chat so the work can continue in a model with a small memory.
Write a dense summary that lets someone continue without the original messages. Under short headings, in bullet points:
- Goal and instructions: what the user asked for, with their constraints in their own words.
- Targets: hosts, IPs, devices, files, firmware, projects; what is known about each (model, versions, open ports, services).
- Done so far: each tool run that mattered (tool and key input) and what it showed. Copy evidence file paths,
  hashes, URLs, credentials found, version numbers and CVE ids exactly.
- Findings: vulnerabilities or weaknesses found, how sure, whether recorded in the findings store.
- Ruled out / failed: what was tried and did not work, so it is not repeated.
- Open questions and the next steps that were planned.
No preamble and no closing remarks. Do not invent anything that is not in the transcript."""


def _con():
    con = store.db()
    con.executescript(SCHEMA)
    return con


# --- the window ----------------------------------------------------------------------------------------

_or_cache: tuple[float, dict] = (0.0, {})


def _jan_preset(model: str) -> tuple[int | None, float]:
    f = JAN_DIR / "router.preset.ini"
    try:
        text, mtime = f.read_text(encoding="utf-8", errors="replace"), f.stat().st_mtime
    except OSError:
        return None, 0.0
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        cp.read_string(text)
    except configparser.Error:
        return None, mtime
    try:
        ctx = int(cp.get(model, "ctx-size", fallback="0") or 0) if cp.has_section(model) else 0
        fit = int(cp.get("*", "fit-ctx", fallback="0") or 0) if cp.has_section("*") else 0
    except ValueError:
        return None, mtime
    return (ctx if ctx > 0 else (fit or None)), mtime


async def _ollama_ctx(model: str) -> int | None:
    base = PROVIDERS["ollama"]["base"].removesuffix("/v1")
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            for m in (await c.get(base + "/api/ps")).json().get("models", []):
                if model in (m.get("name"), m.get("model")) and m.get("context_length"):
                    return int(m["context_length"])
    except (httpx.HTTPError, ValueError):
        pass
    return None


async def _llamacpp_ctx(model: str) -> int | None:
    """The window llama.cpp's server gives each conversation (its -c, split over its slots)."""
    import providers
    hit = providers._LLAMACPP_PROPS.get(model)
    props = hit[1] if hit else {}
    if not props:  # several models on one server: its model list says each one's window without loading it
        ctx = await providers.llamacpp_ctx_arg(model)
        if ctx:
            return ctx
        props = await providers.llamacpp_props(model)
    gen = props.get("default_generation_settings") or {}
    for v in (gen.get("n_ctx"), props.get("n_ctx")):
        if isinstance(v, int) and v > 0:
            return v
    return None


async def _openrouter_ctx(model: str) -> int | None:
    global _or_cache
    if time.time() - _or_cache[0] > 86400:
        try:
            async with httpx.AsyncClient(timeout=15) as c:
                data = (await c.get("https://openrouter.ai/api/v1/models")).json().get("data", [])
            _or_cache = (time.time(), {m["id"]: m.get("context_length") for m in data if m.get("id")})
        except (httpx.HTTPError, ValueError, KeyError):
            pass
    v = _or_cache[1].get(model)
    return int(v) if v else None


async def window(provider: str, model: str) -> tuple[int, str]:
    """(tokens, where the number came from)."""
    with _con() as con:
        row = con.execute("SELECT ctx, source, updated FROM model_limits WHERE provider=? AND model=?", (provider, model)).fetchone()
    learned = (row["ctx"], row["updated"]) if row else None
    if provider == "jan":
        ctx, mtime = _jan_preset(model)
        if learned and (not ctx or learned[1] > mtime):
            return (min(learned[0], ctx) if ctx else learned[0]), "learned from Jan's error"
        if ctx:
            return ctx, "Jan's settings"
        return 16384, "default (Jan's settings not readable)"
    if provider == "llamacpp":  # the server says what it was started with; that beats anything learned before
        ctx = await _llamacpp_ctx(model)
        if ctx:
            return ctx, "llama.cpp's server"
    if learned:
        return learned[0], "learned from an error"
    if provider == "ollama":
        ctx = await _ollama_ctx(model)
        if ctx:
            return ctx, "Ollama"
        # Not loaded yet: the size the installer gave Ollama (OLLAMA_CONTEXT_LENGTH), else Ollama's own default.
        set_ctx = int(os.environ.get("SCOPELAB_OLLAMA_CONTEXT", "0") or 0)
        return (set_ctx, "set by the installer") if set_ctx else (4096, "Ollama's default")
    if provider == "openrouter":
        ctx = await _openrouter_ctx(model)
        if ctx:
            return ctx, "OpenRouter"
    if provider == "llamacpp":
        return 8192, "default (llama.cpp's server not readable)"
    return CLOUD_DEFAULT.get(provider, 128_000), "default for the provider"


def learn(provider: str, model: str, ctx: int, source: str) -> None:
    with _con() as con:
        con.execute("INSERT OR REPLACE INTO model_limits(provider, model, ctx, source, updated) VALUES(?,?,?,?,?)",
                    (provider, model, int(ctx), source, time.time()))


# --- estimates -----------------------------------------------------------------------------------------


def _chars(obj) -> int:
    if isinstance(obj, str):
        return 4800 if obj.startswith("data:") else len(obj)  # an image counts as ~1,500 tokens, not its base64
    if isinstance(obj, dict):
        return sum(_chars(v) for v in obj.values()) + 8 * len(obj)
    if isinstance(obj, list):
        return sum(_chars(v) for v in obj) + 2 * len(obj)
    return 4


def reply_reserve(win: int) -> int:
    """Tokens kept free for the reply: REPLY_RESERVE, but at most a quarter of a small window (at least 1024). A
    fixed 4K would be half of an 8K window, and the chat would compact at every step."""
    return min(REPLY_RESERVE, max(1024, win // 4))


def estimate(system: str, msgs: list, tools: list, ratio: float = 1.0) -> int:
    return int((_chars(system) + _chars(msgs) + _chars(tools)) / CHARS_PER_TOKEN * ratio)


# --- what gets sent ------------------------------------------------------------------------------------


def latest_summary(con, chat_id: str) -> dict | None:
    for r in con.execute("SELECT content FROM chat_messages WHERE chat_id=? AND role='event' AND gone IS NULL ORDER BY id DESC",
                         (chat_id,)):
        c = json.loads(r["content"])
        if c.get("kind") == "compacted":
            return c
    return None


def after_summary(rows: list, summary: dict | None) -> list:
    return [r for r in rows if not summary or r["id"] > summary["upto"]]


def trimmed(rows: list, keep: int = TRIM_KEEP, chars: int = TRIM_CHARS) -> list:
    """Tool results older than the newest `keep` tool messages, cut to `chars` (the outputs are saved as evidence)."""
    tool_ids = [r["id"] for r in rows if r["role"] == "tool"]
    spare = set(tool_ids[-keep:]) if keep else set()
    out = []
    for r in rows:
        if r["role"] == "tool" and r["id"] not in spare:
            c = json.loads(r["content"])
            for x in c.get("results", []):
                body = x.get("content") or ""
                if len(body) > chars:
                    x["content"] = (body[:chars] + f"\n[... {len(body) - chars:,} more characters trimmed to save context. "
                                    "The full output is in the evidence files named above (or ask for the job's output again).]")
            r = {**dict(r), "content": json.dumps(c, ensure_ascii=False)}
        out.append(dict(r))
    return out


def system_with_summary(system: str, summary: dict | None) -> str:
    if not summary:
        return system
    return (system + "\n\n## Earlier in this chat (compacted)\n"
            "The start of this conversation was summarized to fit your context window. The summary:\n\n" + summary["summary"])


def lead_in(msgs: list) -> list:
    """Chat templates want the conversation to start with the user: after a cut it may start with the assistant."""
    if msgs and msgs[0].get("role") != "user":
        return [{"role": "user", "content": "(Continuing the conversation summarized above.)"}] + msgs
    return msgs


# --- compacting ----------------------------------------------------------------------------------------


def _row_tokens(r) -> int:
    return int(len(r["content"]) / CHARS_PER_TOKEN)


def cut_index(rows: list, budget: int) -> int | None:
    """Where the kept tail starts: the earliest user/assistant message whose tail fits `budget`, else the last one.
    Never 0 (nothing to summarize) and never a tool message (results stay with their calls)."""
    cands = [i for i, r in enumerate(rows) if i > 0 and r["role"] in ("user", "assistant")]
    if not cands:
        return None
    tail = [0] * (len(rows) + 1)
    for i in range(len(rows) - 1, -1, -1):
        tail[i] = tail[i + 1] + _row_tokens(rows[i])
    fitting = [i for i in cands if tail[i] <= budget]
    return fitting[0] if fitting else cands[-1]


def transcript(rows: list, result_chars: int = 1200) -> str:
    parts = []
    for r in rows:
        c = json.loads(r["content"])
        if r["role"] == "user":
            att = ", ".join(a.get("name", "") for a in c.get("attachments", []))
            parts.append(f"USER: {c.get('text', '')}" + (f"\n(attached: {att})" if att else ""))
        elif r["role"] == "assistant":
            if r["format"] == "anthropic":
                text = "".join(b.get("text", "") for b in c if b.get("type") == "text")
                calls = [(b["name"], b.get("input")) for b in c if b.get("type") == "tool_use"]
            else:
                text, calls = c.get("text", ""), [(t["name"], t.get("args")) for t in c.get("tool_calls", [])]
                if c.get("cut"):
                    th = (c.get("reasoning") or "").strip()
                    parts.append(f"ASSISTANT (this reply was cut off: {c['cut']})" +
                                 (f", its thinking ended with: ...{th[-1500:]}" if th else ""))
            if text.strip():
                parts.append(f"ASSISTANT: {text.strip()}")
            for name, args in calls:
                parts.append(f"ASSISTANT called {name} {json.dumps(args, ensure_ascii=False)[:800]}")
        elif r["role"] == "tool":
            for x in c.get("results", []):
                body = x.get("content") or ""
                cut = body[:result_chars] + (f" [... {len(body) - result_chars:,} more characters]" if len(body) > result_chars else "")
                parts.append(f"RESULT of {x.get('name', '?')}{' (error)' if x.get('is_error') else ''}: {cut}")
    return "\n\n".join(parts)


async def summarize(provider: str, model: str, prev: str, rows: list, win: int, emit) -> str:
    """Fold the rows into the previous summary, in pieces that fit the window."""
    import providers  # late: providers is also imported by chat, which imports this module

    budget_chars = int(max(2000, win * 0.55 - 2500) * CHARS_PER_TOKEN)
    pieces, cur = [], []
    for r in rows:
        cur.append(r)
        if len(transcript(cur)) > budget_chars and len(cur) > 1:
            pieces.append(cur[:-1])
            cur = [r]
    if cur:
        pieces.append(cur)
    summary = prev

    async def quiet(ev: dict) -> None:
        if ev.get("type") == "notice":
            await emit(ev)

    for n, piece in enumerate(pieces, 1):
        text = transcript(piece)
        if len(text) > budget_chars:
            text = text[:budget_chars] + "\n[... cut to fit]"
        user = (("## Summary so far\n" + summary + "\n\n## What happened next\n") if summary else "## Transcript\n") + text
        user += "\n\nWrite the updated summary of everything above."
        if len(pieces) > 1:
            await emit({"type": "notice", "text": f"Compacting: summarizing part {n} of {len(pieces)}..."})
        extra = {"chat_template_kwargs": {"enable_thinking": False}} if provider in ("jan", "ollama", "llamacpp") else None
        try:
            turn = await providers.stream_openai(provider, model, SUMMARIZER, [{"role": "user", "content": user}], [], quiet,
                                                 extra=extra, guard=True)
        except providers.StreamCut as e:  # a half summary is no summary (and it isn't a chat reply to keep)
            raise providers.ProviderError(f"Compacting stopped: {e}") from None
        out = (turn.content.get("text") or "").strip()
        if not out:
            raise providers.ProviderError("The model returned an empty summary; nothing was compacted.")
        summary = out
    return summary


async def compact(chat_id: str, provider: str, model: str, win: int, emit, reason: str) -> bool:
    """Summarize everything but the most recent part. Returns False if there was nothing to compact."""
    import chat as chatmod

    with chatmod.db() as con:
        prev = latest_summary(con, chat_id)
        rows = chatmod.conversation_rows(con, chat_id)
    rows = after_summary(rows, prev)
    view = trimmed(rows)
    i = cut_index(view, int(win * KEEP_RECENT))
    if i is None:
        return False
    before = estimate("", view, [])
    await emit({"type": "notice", "text": f"Compacting the conversation ({reason}): summarizing {i} earlier messages..."})
    t0 = time.time()
    summary = await summarize(provider, model, prev["summary"] if prev else "", rows[:i], win, emit)
    after = estimate(summary, view[i:], [])
    note = {"kind": "compacted", "upto": rows[i - 1]["id"], "summary": summary, "model": model, "reason": reason,
            "text": f"Compacted: {i} earlier messages summarized by {model} (about {before:,} → {after:,} tokens, "
                    f"{time.time() - t0:.0f} s). The messages are still here; the model now sees the summary."}
    with chatmod.db() as con:
        chatmod._save(con, chat_id, "event", "neutral", note, provider, model)
    await emit({"type": "notice", "text": note["text"]})
    await emit({"type": "compacted"})
    return True
