"""Model providers for the console's chat: Claude through the Anthropic SDK, everything else through its
OpenAI-compatible chat API (Gemini, OpenAI, OpenRouter, xAI, DeepSeek, Mistral, Groq, and Jan's local models).

Each adapter streams normalized events and returns one turn: what to store, the tool calls, usage and stop reason.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import AsyncIterator, Awaitable, Callable

import anthropic
import httpx2 as httpx

import keys

PROVIDERS: dict[str, dict] = {
    "anthropic": {"label": "Anthropic (Claude)", "kind": "anthropic", "needs_key": True,
                  "default_models": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
                  "key_url": "https://platform.claude.com/settings/keys"},
    "google": {"label": "Google Gemini", "kind": "openai", "needs_key": True,
               "base": "https://generativelanguage.googleapis.com/v1beta/openai", "key_url": "https://aistudio.google.com/apikey"},
    "openai": {"label": "OpenAI", "kind": "openai", "needs_key": True, "base": "https://api.openai.com/v1",
               "key_url": "https://platform.openai.com/api-keys"},
    "openrouter": {"label": "OpenRouter", "kind": "openai", "needs_key": True, "base": "https://openrouter.ai/api/v1",
                   "key_url": "https://openrouter.ai/settings/keys"},
    "xai": {"label": "xAI (Grok)", "kind": "openai", "needs_key": True, "base": "https://api.x.ai/v1", "key_url": "https://console.x.ai"},
    "deepseek": {"label": "DeepSeek", "kind": "openai", "needs_key": True, "base": "https://api.deepseek.com/v1",
                 "key_url": "https://platform.deepseek.com/api_keys"},
    "mistral": {"label": "Mistral", "kind": "openai", "needs_key": True, "base": "https://api.mistral.ai/v1",
                "key_url": "https://console.mistral.ai/api-keys"},
    "groq": {"label": "Groq", "kind": "openai", "needs_key": True, "base": "https://api.groq.com/openai/v1",
             "key_url": "https://console.groq.com/keys"},
    "jan": {"label": "Local (Jan)", "kind": "openai", "needs_key": False,
            "base": os.environ.get("SCOPELAB_JAN_URL", "http://host.docker.internal:1337/v1"), "local": True},
    "ollama": {"label": "Local (Ollama)", "kind": "openai", "needs_key": False,
               "base": os.environ.get("SCOPELAB_OLLAMA_URL", "http://host.docker.internal:11434/v1"), "local": True},
    # llama.cpp's own server (llama-server), for models Jan's and Ollama's engines can't run yet: a new architecture
    # (Qwen4 needs llama.cpp from 3 Dec 2026 on) or a GGUF in several parts (Ollama can't pull those).
    "llamacpp": {"label": "Local (llama.cpp)", "kind": "openai", "needs_key": False,
                 "base": os.environ.get("SCOPELAB_LLAMACPP_URL", "http://host.docker.internal:8080/v1"), "local": True},
    # Claude Code in the agents container as the chat's lead, signed in as the user (their Claude plan and its CVP),
    # or on the Anthropic key when no sign-in is saved. Full model names pick the version; Claude Code's short names
    # (opus, sonnet, haiku) mean its newest of each. Any other name your plan has can be typed in.
    "claude-code": {"label": "Claude Code (your sign-in)", "kind": "claude-code", "needs_key": False,
                    "default_models": ["claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-5",
                                       "claude-haiku-5-5", "opus", "sonnet", "haiku"]},
}

# Any provider's address can be overridden (a proxy, or a stand-in model in tests): SCOPELAB_<PROVIDER>_URL.
for _pid, _p in PROVIDERS.items():
    if "base" in _p and os.environ.get(f"SCOPELAB_{_pid.upper()}_URL"):
        _p["base"] = os.environ[f"SCOPELAB_{_pid.upper()}_URL"]

# Claude models that take adaptive thinking and effort (4.6 and later, the 5.x families).
_ADAPTIVE = re.compile(r"^claude-(?:(?:opus|sonnet)-(?:4-[6-9]|[5-9])|haiku-[5-9]|fable-\d|mythos-\d)")
_NOT_CHAT = re.compile(r"embed|sentence-transformer|tts|whisper|imagen|image|audio|moderation|rerank|veo|aqa", re.I)


class ProviderError(Exception):
    pass


class ContextOverflow(ProviderError):
    """The provider refused the request as longer than the model's context window."""
    def __init__(self, msg: str, n_ctx: int | None = None):
        super().__init__(msg)
        self.n_ctx = n_ctx


class LoopDetected(ProviderError):
    """The model started repeating itself, or thought far too long without acting; the stream was cut off."""
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class StreamCut(ProviderError):
    """The server ended the reply before the model finished (no finish reason, no [DONE]) or the connection dropped
    mid-reply. `turn` holds what had arrived; its tool calls were incomplete and are left out."""
    def __init__(self, msg: str, why: str, turn: "Turn", seconds: float):
        super().__init__(msg)
        self.why, self.turn, self.seconds = why, turn, seconds


# Jan's Local API Server ends any request after its "Request timeout" (Settings > Local API Server; 600 s by default):
# it logs "Stream error: error decoding response body" and closes the stream as if the reply were complete.
JAN_PROXY_TIMEOUT_HINT = ("Jan's Local API Server stops every request after its \"Request timeout\" (600 seconds unless "
                          "changed). To give local models longer per step: in Jan, Settings > Local API Server, stop the "
                          "server, set Request timeout to 3600, start it again.")


def _mins(seconds: float) -> str:
    s = int(round(seconds))
    return f"{s // 60} min {s % 60} s" if s >= 60 else f"{s} s"


_OVERFLOW = re.compile(r"exceed_context|context[_ ](?:length|size|window)|maximum context|too many tokens|prompt is too long"
                       r"|input token count|exceeds the (?:maximum|available)|reduce the length", re.I)
_N_CTX = [re.compile(p, re.I) for p in (r'"n_ctx"\s*:\s*(\d+)', r"maximum context length is (\d+)",
                                        r"maximum number of tokens allowed \((\d+)\)", r"context (?:size|length|window)(?: is| of)? (\d{4,})")]


def _overflow(detail: str) -> ContextOverflow | None:
    if not _OVERFLOW.search(detail):
        return None
    n = None
    for rx in _N_CTX:
        if m := rx.search(detail):
            n = int(m.group(1))
            break
    return ContextOverflow(f"The conversation is longer than the model's context window: {detail[:300]}", n)


# Local models only: thinking longer than this in one step, without acting, is cut off (about 9K tokens).
LOCAL_THINK_CHARS = int(os.environ.get("SCOPELAB_LOCAL_THINK_CHARS", "36000"))


def _repeating(s: str) -> bool:
    """True if the end of `s` is one chunk repeated: 3+ times for long chunks, more for short ones."""
    tail = s[-5000:]
    n = len(tail)
    for size in range(20, min(1600, n // 3) + 1):
        a = tail[-size:]
        if tail[-2 * size:-size] != a or tail[-3 * size:-2 * size] != a or not a.strip():
            continue
        need = 3 if size >= 80 else (5 if size >= 40 else 8)
        if n >= need * size and all(tail[-(k + 1) * size:-k * size] == a for k in range(3, need)):
            return True
    return False


class LoopGuard:
    def __init__(self, think_limit: int = 0):
        self.buf = {"text": "", "thinking": ""}
        self.since = {"text": 0, "thinking": 0}
        self.think_limit = think_limit
        self.thought = 0

    def feed(self, kind: str, delta: str) -> str | None:
        self.buf[kind] = (self.buf[kind] + delta)[-6000:]
        if kind == "thinking":
            self.thought += len(delta)
            if self.think_limit and self.thought > self.think_limit:
                return f"thought for about {self.thought // 4000}K tokens in one step without acting"
        self.since[kind] += len(delta)
        if self.since[kind] >= 250:
            self.since[kind] = 0
            if _repeating(self.buf[kind]):
                return "started repeating itself" + (" while thinking" if kind == "thinking" else "")
        return None


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict | None
    parse_error: str = ""
    raw: str = ""  # what the model wrote, kept when it wasn't valid JSON, so the chat can show it


class ArgProgress:
    """While a model writes a tool call's input (a whole file can take minutes on a local model), tell the chat how
    far it got: a "tool_args" event with the length so far and the latest part, at most about once a second."""
    def __init__(self, emit: Emit):
        self.emit = emit
        self.last: dict[str, tuple[float, int]] = {}

    async def feed(self, tid: str, name: str, text: str) -> None:
        t, n = self.last.get(tid, (0.0, 0))
        now = time.monotonic()
        if now - t >= 1.0 or len(text) - n >= 2000:
            self.last[tid] = (now, len(text))
            await self.emit({"type": "tool_args", "id": tid, "name": name, "chars": len(text), "tail": text[-600:]})


@dataclass
class Turn:
    """One model response: what to store, and what to do next."""
    format: str  # "anthropic" (raw content blocks, replayed unchanged) or "neutral"
    content: object
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = ""
    usage: dict = field(default_factory=dict)
    refusal: dict | None = None
    model: str = ""


Emit = Callable[[dict], Awaitable[None]]

# --- model lists ---------------------------------------------------------------------------------------

_model_cache: dict[str, tuple[float, list[str]]] = {}


async def list_models(provider: str, refresh: bool = False) -> list[str]:
    p = PROVIDERS[provider]
    cached = _model_cache.get(provider)
    if cached and not refresh and time.time() - cached[0] < 600:
        return cached[1]
    if p["kind"] == "claude-code":
        return list(p["default_models"])
    key = keys.get_key(provider)
    if p["needs_key"] and not key:
        raise ProviderError("No key saved for this provider.")
    if p["kind"] == "anthropic":
        client = anthropic.AsyncAnthropic(api_key=key, max_retries=1, timeout=20)
        try:
            ids = [m.id async for m in client.models.list(limit=100)]
        except anthropic.AuthenticationError:
            raise ProviderError("Anthropic rejected the key.")
        except anthropic.APIConnectionError as e:
            raise ProviderError(f"Can't reach Anthropic: {e}")
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Anthropic error {e.status_code}: {e.message}")
        ids = sorted(set(ids), key=lambda m: (0 if _ADAPTIVE.match(m) else 1, m))
    else:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        try:
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.get(p["base"] + "/models", headers=headers)
        except httpx.HTTPError as e:
            raise ProviderError(f"Can't reach {p['label']}: {e}")
        if r.status_code in (401, 403):
            raise ProviderError(f"{p['label']} rejected the key ({r.status_code}).")
        if r.status_code >= 400:
            raise ProviderError(f"{p['label']} error {r.status_code}: {r.text[:300]}")
        data = r.json().get("data", [])
        ids = [str(m.get("id", "")).removeprefix("models/") for m in data]
        ids = sorted({i for i in ids if i and not _NOT_CHAT.search(i)})
        if provider == "google":
            ids = [i for i in ids if i.startswith("gemini")]
    _model_cache[provider] = (time.time(), ids)
    return ids


# --- Anthropic (Claude) --------------------------------------------------------------------------------


async def stream_anthropic(model: str, system: str, messages: list[dict], tools: list[dict], effort: str,
                           emit: Emit) -> Turn:
    key = keys.get_key("anthropic")
    if not key:
        raise ProviderError("No Anthropic key saved. Add it under Models & keys.")
    client = anthropic.AsyncAnthropic(api_key=key, max_retries=2)
    params: dict = {"model": model, "max_tokens": 64000, "system": system, "messages": messages,
                    "cache_control": {"type": "ephemeral"}}
    if _ADAPTIVE.match(model):
        params["thinking"] = {"type": "adaptive", "display": "summarized"}
        if effort:
            params["output_config"] = {"effort": effort}
    if tools:
        params["tools"] = [{"name": t["name"], "description": t["description"][:4000], "input_schema": t["schema"],
                            "eager_input_streaming": True} for t in tools]
    json_retries = 0
    while True:
        blocks: dict[int, dict] = {}
        progress = ArgProgress(emit)
        try:
            async with client.messages.stream(**params) as stream:
                async for event in stream:
                    if event.type == "content_block_delta":
                        if event.delta.type == "text_delta":
                            await emit({"type": "text", "delta": event.delta.text})
                        elif event.delta.type == "thinking_delta":
                            await emit({"type": "thinking", "delta": event.delta.thinking})
                        elif event.delta.type == "input_json_delta" and event.index in blocks:
                            b = blocks[event.index]
                            b["json"] += event.delta.partial_json
                            await progress.feed(b["id"], b["name"], b["json"])
                    elif event.type == "content_block_start" and event.content_block.type == "tool_use":
                        blocks[event.index] = {"id": event.content_block.id, "name": event.content_block.name, "json": ""}
                        await emit({"type": "tool_pending", "id": event.content_block.id, "name": event.content_block.name})
                msg = await stream.get_final_message()
            break
        except ValueError:
            # Tool-input JSON the SDK could not parse at all: no tool_use id to answer, so re-issue the turn.
            json_retries += 1
            if json_retries > 2:
                raise ProviderError("The model produced tool input that could not be parsed, three times in a row.")
            await emit({"type": "notice", "text": "Tool input came back malformed; asking again."})
        except anthropic.AuthenticationError:
            raise ProviderError("Anthropic rejected the key.")
        except anthropic.PermissionDeniedError as e:
            raise ProviderError(f"Anthropic refused access: {e.message}")
        except anthropic.NotFoundError:
            raise ProviderError(f"Model {model} not found for this key.")
        except anthropic.RateLimitError:
            raise ProviderError("Rate limited by Anthropic, even after retries. Try again shortly.")
        except anthropic.BadRequestError as e:
            raise ProviderError(f"Anthropic rejected the request: {e.message}")
        except anthropic.APIStatusError as e:
            raise ProviderError(f"Anthropic error {e.status_code}: {e.message}")
        except anthropic.APIConnectionError as e:
            raise ProviderError(f"Can't reach Anthropic: {e}")

    raw = msg.to_dict()
    turn = Turn(format="anthropic", content=raw.get("content", []), stop_reason=msg.stop_reason or "", model=msg.model)
    u = msg.usage
    turn.usage = {"input": u.input_tokens, "output": u.output_tokens,
                  "cache_read": getattr(u, "cache_read_input_tokens", None) or 0,
                  "cache_write": getattr(u, "cache_creation_input_tokens", None) or 0}
    if msg.stop_reason == "refusal":
        sd = getattr(msg, "stop_details", None)
        turn.refusal = {"category": getattr(sd, "category", None), "explanation": getattr(sd, "explanation", None)}
    for b in msg.content:
        if b.type == "tool_use":
            turn.tool_calls.append(ToolCall(id=b.id, name=b.name, args=b.input if isinstance(b.input, dict) else None,
                                            parse_error="" if isinstance(b.input, dict) else "input was not an object"))
    return turn


# --- OpenAI-compatible -----------------------------------------------------------------------------------


def _clean_schema(schema):
    """Drop schema keys some OpenAI-compatible providers reject (titles, $schema)."""
    if isinstance(schema, dict):
        return {k: _clean_schema(v) for k, v in schema.items() if k not in ("title", "$schema")}
    if isinstance(schema, list):
        return [_clean_schema(v) for v in schema]
    return schema


async def free_ollama_gpu(emit: Emit | None = None) -> None:
    """Jan and Ollama share one 12 GB graphics card: before a Jan model runs, ask Ollama to unload what it holds.
    (Jan's own API can't unload; Jan itself swaps its models when its 'max loaded models' is 1.)"""
    base = PROVIDERS["ollama"]["base"].removesuffix("/v1")
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            running = (await c.get(base + "/api/ps")).json().get("models", [])
            for m in running:
                await c.post(base + "/api/generate", json={"model": m["name"], "keep_alive": 0})
                if emit:
                    await emit({"type": "notice", "text": f"Unloaded {m['name']} from Ollama to make room on the GPU."})
    except (httpx.HTTPError, ValueError):
        pass  # Ollama not running: nothing to free


# Jan keeps one chat model loaded plus a slot for its embedding model, and while that slot is empty a second
# chat model can load beside the first and overflow 12 GB (that crashed Jan's engine once). So the console never
# has two Jan requests in flight: one at a time, in order.
JAN_LOCK = asyncio.Lock()


# How long a Jan model thinks. Jan's llama.cpp passes chat_template_kwargs to the model's chat template; the Qwen3.8
# templates (Qwensploit, Huihui Qwen) take reasoning_effort xhigh | medium | low and default to xhigh, which adds
# "think carefully ... validate key assumptions, consider plausible alternatives" to every step: the model circled
# for minutes ("actually, let me reconsider") before each tool call. The console sends medium (no added instruction)
# unless the chat picks low or xhigh ("high" in the menu). Templates without the variable (Gemma) ignore it.
JAN_EFFORTS = ("low", "medium", "xhigh")


def jan_effort(effort: str) -> str:
    return effort if effort in JAN_EFFORTS else "medium"


# llama.cpp's server runs whatever model it was started with, or several (router mode: one address, each model loaded
# when a chat asks for it and put to sleep when idle). Each model's chat template has its own thinking levels: Qwen3.8's
# take low | medium | xhigh, Qwen4's xhigh | high | low | off (and stop with an error on any other value). So the
# console reads the template from the server (/props) and sends only a level that template names: the chat's low or
# xhigh, else medium, else high (Qwen4's own default). A template without levels gets none.
_LLAMACPP_PROPS: dict[str, tuple[float, dict]] = {}


async def llamacpp_props(model: str = "", wait: float = 5) -> dict:
    """The server's /props (n_ctx, chat_template), cached for ten minutes. {} when it can't be read. In router mode,
    asking about a model that isn't loaded loads it: a caller about to use the model passes a longer wait."""
    hit = _LLAMACPP_PROPS.get(model)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    base = PROVIDERS["llamacpp"]["base"].removesuffix("/v1")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(wait, connect=5)) as c:
            r = await c.get(base + "/props", params={"model": model} if model else None)
            props = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        props = {}
    if isinstance(props, dict) and props:
        _LLAMACPP_PROPS[model] = (time.time(), props)
        return props
    return {}


def ctx_from_args(args) -> int | None:
    """The --ctx-size (-c) in a model's launch arguments, as router mode lists them."""
    args = [str(a) for a in (args or [])]
    for i, a in enumerate(args[:-1]):
        if a in ("--ctx-size", "-c") and args[i + 1].isdigit() and int(args[i + 1]) > 0:
            return int(args[i + 1])
    return None


async def llamacpp_ctx_arg(model: str) -> int | None:
    """The window a router-mode server starts this model with, read from its model list (loads nothing)."""
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            data = (await c.get(PROVIDERS["llamacpp"]["base"] + "/models")).json().get("data", [])
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    for m in data:
        if isinstance(m, dict) and m.get("id") == model and isinstance(m.get("status"), dict):
            return ctx_from_args(m["status"].get("args"))
    return None


def template_effort(template: str, effort: str) -> str | None:
    if "reasoning_effort" not in (template or ""):
        return None
    named = set(re.findall(r"""['"](off|low|medium|high|xhigh)['"]""", template))
    for level in ((effort,) if effort in ("low", "xhigh") else ()) + ("medium", "high"):
        if level in named:
            return level
    return None


async def free_llamacpp_gpu(emit: Emit | None = None) -> None:
    """Before a Jan or Ollama model runs, ask llama.cpp's server to unload the models it holds (router mode has an
    unload command; a server started with one model has none and keeps it, so nothing happens there)."""
    p = PROVIDERS["llamacpp"]
    base = p["base"].removesuffix("/v1")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=3)) as c:
            data = (await c.get(p["base"] + "/models")).json().get("data", [])
            for m in data:
                st = m.get("status") if isinstance(m, dict) else None
                if isinstance(st, dict) and st.get("value") in ("loaded", "loading", "sleeping"):
                    r = await c.post(base + "/models/unload", json={"model": m["id"]})
                    if r.status_code == 200 and emit and st.get("value") != "sleeping":
                        await emit({"type": "notice", "text": f"Unloaded {m['id']} from llama.cpp's server to make room on the GPU."})
    except (httpx.HTTPError, ValueError, AttributeError, KeyError):
        pass  # no llama.cpp server running: nothing to free


async def stream_openai(provider: str, model: str, system: str, messages: list[dict], tools: list[dict],
                        emit: Emit, extra: dict | None = None, guard: bool = True, effort: str = "") -> Turn:
    # One graphics card, three local engines: each makes room before it runs (Jan can't be asked to unload).
    if provider == "jan":
        if JAN_LOCK.locked():
            await emit({"type": "notice", "text": "Waiting for another chat's Jan request to finish (one local model at a time)."})
        async with JAN_LOCK:
            await free_ollama_gpu(emit)
            await free_llamacpp_gpu(emit)
            return await _stream_openai(provider, model, system, messages, tools, emit, extra, guard, effort)
    if provider == "ollama":
        await free_llamacpp_gpu(emit)
    elif provider == "llamacpp":
        await free_ollama_gpu(emit)
    return await _stream_openai(provider, model, system, messages, tools, emit, extra, guard, effort)


async def _stream_openai(provider: str, model: str, system: str, messages: list[dict], tools: list[dict],
                         emit: Emit, extra: dict | None = None, guard: bool = True, effort: str = "") -> Turn:
    p = PROVIDERS[provider]
    key = keys.get_key(provider)
    if p["needs_key"] and not key:
        raise ProviderError(f"No {p['label']} key saved. Add it under Models & keys.")
    body: dict = {"model": model, "messages": [{"role": "system", "content": system}] + messages, "stream": True}
    if provider in ("jan", "ollama", "llamacpp", "openai", "openrouter", "groq", "deepseek", "xai"):
        body["stream_options"] = {"include_usage": True}  # token counts in the last chunk
    if tools:
        body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"][:1000],
                                                           "parameters": _clean_schema(t["schema"])}} for t in tools]
    if extra:
        body.update(extra)
    if provider == "jan":
        kw = dict(body.get("chat_template_kwargs") or {})
        if kw.get("enable_thinking", True):
            kw.setdefault("reasoning_effort", jan_effort(effort))
        body["chat_template_kwargs"] = kw
    if provider == "llamacpp":
        kw = dict(body.get("chat_template_kwargs") or {})
        if kw.get("enable_thinking", True) and "reasoning_effort" not in kw:
            level = template_effort((await llamacpp_props(model, wait=300)).get("chat_template", ""), effort)
            if level:
                kw["reasoning_effort"] = level
        if kw:
            body["chat_template_kwargs"] = kw
    headers ={"Authorization": f"Bearer {key}"} if key else {}
    watch = LoopGuard(LOCAL_THINK_CHARS if p.get("local") else 0) if guard else None
    progress = ArgProgress(emit)
    text, reasoning, refusal_text = [], [], []
    calls: dict[int, dict] = {}
    finish, usage, done, dropped = "", {}, False, ""
    t0 = time.monotonic()
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(900, connect=15)) as c:
            async with c.stream("POST", p["base"] + "/chat/completions", json=body, headers=headers) as r:
                if r.status_code >= 400:
                    detail = (await r.aread()).decode(errors="replace")[:600]
                    if r.status_code in (401, 403):
                        raise ProviderError(f"{p['label']} rejected the key ({r.status_code}).")
                    if r.status_code in (400, 413, 422, 500) and (ov := _overflow(detail)):
                        raise ov
                    raise ProviderError(f"{p['label']} error {r.status_code}: {detail}")
                async for line in r.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        done = True
                        break
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue
                    if chunk.get("error"):
                        if ov := _overflow(json.dumps(chunk["error"])):
                            raise ov
                        raise ProviderError(f"{p['label']}: {chunk['error']}")
                    if chunk.get("usage"):
                        usage = {"input": chunk["usage"].get("prompt_tokens"), "output": chunk["usage"].get("completion_tokens")}
                    for choice in chunk.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            text.append(delta["content"])
                            await emit({"type": "text", "delta": delta["content"]})
                            if watch and (why := watch.feed("text", delta["content"])):
                                raise LoopDetected(why)
                        if isinstance(delta.get("refusal"), str) and delta["refusal"]:
                            refusal_text.append(delta["refusal"])
                        rc = delta.get("reasoning_content") or delta.get("reasoning")
                        if isinstance(rc, str) and rc:
                            reasoning.append(rc)
                            await emit({"type": "thinking", "delta": rc})
                            if watch and (why := watch.feed("thinking", rc)):
                                raise LoopDetected(why)
                        for tc in delta.get("tool_calls") or []:
                            slot = calls.setdefault(tc.get("index", len(calls)), {"id": "", "name": "", "args": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            if fn.get("name"):
                                slot["name"] += fn["name"]
                                await emit({"type": "tool_pending", "id": slot["id"], "name": slot["name"]})
                            if fn.get("arguments"):
                                slot["args"] += fn["arguments"]
                                if slot["id"]:
                                    await progress.feed(slot["id"], slot["name"], slot["args"])
                        if choice.get("finish_reason"):
                            finish = choice["finish_reason"]
    except httpx.HTTPError as e:
        if not (text or reasoning or calls):
            raise ProviderError(f"Can't reach {p['label']}: {e}")
        dropped = f"the connection dropped ({type(e).__name__})"

    if dropped or not (done or finish):
        # Ended early: keep what arrived (the console saves it and lets the model carry on from it). Tool calls that
        # were still being written are incomplete: close their cards here, never run them.
        secs = time.monotonic() - t0
        for slot in calls.values():
            if slot["id"]:
                await emit({"type": "tool_end", "id": slot["id"], "name": slot["name"], "error": True, "ms": 0,
                            "preview": "Not run: the reply was cut off while this call was being written."})
        if dropped:
            why = f"{dropped} after {_mins(secs)}"
        elif provider == "jan" and secs >= 590:
            why = f"Jan's {_mins(secs)} limit on one request"
        else:
            why = f"{p['label']} ended the reply after {_mins(secs)} without finishing it"
        msg = f"{model}'s reply was cut off: {why}."
        if provider == "jan" and not dropped and secs >= 590:
            msg += " " + JAN_PROXY_TIMEOUT_HINT
        partial = Turn(format="neutral", content={"text": "".join(text), "reasoning": "".join(reasoning), "tool_calls": [],
                                                   "cut": why, **({"cut_calls": [s["name"] for s in calls.values() if s["name"]]}
                                                                  if calls else {})},
                       tool_calls=[], stop_reason="cut", usage=usage, model=model)
        raise StreamCut(msg, why, partial, secs)

    tool_calls = []
    for _, slot in sorted(calls.items()):
        tid = slot["id"] or f"call_{uuid.uuid4().hex[:12]}"
        try:
            args = json.loads(slot["args"]) if slot["args"].strip() else {}
            err = "" if isinstance(args, dict) else "arguments were not a JSON object"
        except ValueError:
            args, err = None, "arguments were not valid JSON"
        tool_calls.append(ToolCall(id=tid, name=slot["name"], args=args if isinstance(args, dict) else None, parse_error=err,
                                   raw=slot["args"][:20000] if err else ""))
    content = {"text": "".join(text), "reasoning": "".join(reasoning),
               "tool_calls": [{"id": t.id, "name": t.name, "args": t.args, "parse_error": t.parse_error,
                               **({"raw": t.raw} if t.raw else {})} for t in tool_calls]}
    stop = {"length": "max_tokens", "tool_calls": "tool_use", "stop": "end_turn", "content_filter": "refusal"}.get(finish, finish)
    turn = Turn(format="neutral", content=content, tool_calls=tool_calls, stop_reason=stop, usage=usage, model=model)
    if finish == "content_filter":
        turn.refusal = {"category": "content_filter", "explanation": f"{p['label']} filtered the response."}
    elif refusal_text:
        turn.refusal = {"category": "refusal", "explanation": "".join(refusal_text)[:2000]}
    return turn
