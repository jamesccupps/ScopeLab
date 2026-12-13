"""Throwaway-console test of "tools through helpers" (tests/integration/run.sh starts it)."""
import http.cookiejar
import json
import subprocess
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:3091/api"
N = "scopelab-console-leantest"
jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
fails = []


def call(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method="POST" if data is not None else "GET",
                                 headers={"X-ScopeLab": "1", "Content-Type": "application/json"})
    with opener.open(req, timeout=120) as r:
        return json.loads(r.read().decode())


def follow(cid):
    req = urllib.request.Request(f"{BASE}/chats/{cid}/events", headers={"X-ScopeLab": "1"})
    seen = []
    with opener.open(req, timeout=300) as r:
        for raw in r:
            line = raw.decode().strip()
            if not line.startswith("data:"):
                continue
            ev = json.loads(line[5:])
            if ev["type"] in ("notice", "error", "refusal"):
                seen.append(f"{ev['type'].upper()}: {ev.get('text') or ev.get('why') or ''}"[:220])
            if ev["type"] == "done":
                break
    return seen


def turn(cid, text):
    n0 = len(call(f"/chats/{cid}")["messages"])
    call(f"/chats/{cid}/send", {"text": text})
    ev = follow(cid)
    msgs = call(f"/chats/{cid}")["messages"][n0:]
    print(f"\n>>> {text}")
    for e in ev:
        print("    ", e)
    for m in msgs:
        c = m["content"]
        if m["role"] == "assistant":
            print("   LEAD:", (c.get("text") or "")[:500].replace("\n", " | "), "| calls:", [t["name"] for t in c.get("tool_calls", [])],
                  "| thinking:", bool((c.get("reasoning") or "").strip()))
        elif m["role"] == "tool":
            for r in c["results"]:
                print("   RESULT:", r["name"], "ERROR" if r["is_error"] else "ok", "|", r["content"][:300].replace("\n", " | "))
        elif m["role"] == "event":
            print("   EVENT:", c.get("kind"), c.get("category") or "", "|", (c.get("text") or c.get("why") or "")[:160])
    return msgs


def check(label, cond):
    print(("ok   " if cond else "FAIL ") + label)
    if not cond:
        fails.append(label)


def sh(cmd):
    return subprocess.run(["docker", "exec", N, "sh", "-c", cmd], capture_output=True, text=True).stdout


def last_text(msgs):
    t = [m["content"].get("text", "") for m in msgs if m["role"] == "assistant"]
    return t[-1] if t else ""


try:
    call("/auth/setup", {"passphrase": "scopelab-test-only-0011"})
except Exception:
    call("/auth/login", {"passphrase": "scopelab-test-only-0011"})
call("/providers/groq/key", {"key": "test-not-a-real-key"})
call("/providers/claude-code/key", {"key": "test-not-a-real-token"})

# 1. a local lead without the switch: all the tools, no delegate
cid = call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["findings", "web", "team"]})["id"]
m = turn(cid, "TOOLS")
t = last_text(m)
check("local lead without the switch gets the lab tools", "findings__record_finding" in t and "web__web_search" in t)
check("local lead without the switch has team__ask but no team__delegate", "team__ask" in t and "team__delegate" not in t)
full = json.loads(sh("tail -1 /tmp/mock_local.jsonl"))["tools_chars"]

# 2. the switch on: only the helper tools, and the note in the system prompt
call(f"/chats/{cid}/settings", {"tools": ["findings", "web", "team", "via-helpers"]})
check("settings keep via-helpers", "via-helpers" in call(f"/chats/{cid}")["chat"]["tools"])
m = turn(cid, "TOOLS")
t = last_text(m)
check("switch on: only team__ask and team__delegate", t.strip() == "Offered tools: team__ask, team__delegate")
log = json.loads(sh("tail -1 /tmp/mock_local.jsonl"))
check("switch on: system prompt has the helpers note", "don't re-send it to another helper" in log["system_tail"])
print(f"     tool descriptions sent: {full:,} chars without the switch, {log['tools_chars']:,} with it")
check("switch on: tool descriptions much smaller", log["tools_chars"] < full / 2)

# 3. hand work to Claude Code: the chat's request goes with it, sources exclude the switch
m = turn(cid, "LEAN")
task = json.loads(sh("tail -1 /tmp/mock_agentd.jsonl"))
check("Claude Code got the task plus the chat's request", "What this is for" in task["task"] and "TOOLS" in task["task"] and "LEAN" in task["task"])
check("Claude Code got the chat's sources without the switch or team", sorted(task["sources"]) == ["findings", "web"])
check("lead got Claude Code's report", "OK from mock Claude Code" in last_text(m))

# 4. hand work to an API model with the findings tools
m = turn(cid, "LEANAPI")
t = last_text(m)
check("API helper ran a findings tool and saw the chat's request", "Active project" in t and "lead request attached: True" in t)
api = [json.loads(x) for x in sh("cat /tmp/mock_api.jsonl").splitlines()]
check("API helper got only the findings tools", api and all(n.startswith("findings__") for n in api[-1]["tools"]))

# 5. Claude Code flagged: the next hand-off to another helper is blocked
m = turn(cid, "LEANFLAG")
res = [r for x in m if x["role"] == "tool" for r in x["content"]["results"]]
check("first hand-off came back flagged", len(res) >= 1 and "stopped by Anthropic's safeguards" in res[0]["content"])
check("second hand-off to another helper was blocked", len(res) >= 2 and res[1]["content"].startswith("Not run"))
check("the flag is in the chat", any(x["role"] == "event" and x["content"].get("kind") == "refusal" for x in m))

# 6. an API helper declines in its reply: flagged, and team__ask is blocked after it
m = turn(cid, "LEANDECL")
res = [r for x in m if x["role"] == "tool" for r in x["content"]["results"]]
check("API helper's decline came back flagged", len(res) >= 1 and "declined the sub-task or was flagged" in res[0]["content"])
check("team__ask after it was blocked", len(res) >= 2 and res[1]["content"].startswith("Not run"))
subs = [c for c in call("/chats")["chats"] if c.get("parent") == cid or str(c.get("title", "")).startswith(("↳", "Sub-task"))]
print("     sub-chats:", [(c["title"][:50], c["model"]) for c in subs])

# 6a. the chat's Helper menu: the user's pick gets every hand-off, whatever the lead asks for
cid3 = call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["findings", "web", "team", "via-helpers"]})["id"]
menu = call(f"/chats/{cid3}/helpers")
ids = [c["id"] for c in menu["choices"]]
check("Helper menu offers Claude Code on Opus 5 and the API helper", "agent:claude-code@claude-opus-5" in ids and "groq:mock-helper" in ids)
check("Helper menu has no local models for a local lead", not any(i.startswith(("jan:", "ollama:")) for i in ids))
check("Helper menu starts on 'model picks', default Claude Code", menu["helper"] == "" and menu["default"] == "agent:claude-code")
try:
    call(f"/chats/{cid3}/settings", {"helper": "jan:mock-local"})
    check("a local helper for a local lead is refused", False)
except urllib.error.HTTPError as e:
    check("a local helper for a local lead is refused", e.code == 400)
call(f"/chats/{cid3}/settings", {"helper": "agent:claude-code@claude-opus-5"})
check("the pick is saved", call(f"/chats/{cid3}/helpers")["helper"] == "agent:claude-code@claude-opus-5")
m = turn(cid3, "LEANAPI")  # the lead asks for groq:mock-helper
task = json.loads(sh("tail -1 /tmp/mock_agentd.jsonl"))
check("the hand-off went to the pick, on its model", task.get("agent") == "claude-code" and task.get("model") == "claude-opus-5"
      and "Say which project" in task["task"])
evs = [x["content"].get("text", "") for x in call(f"/chats/{cid3}")["messages"] if x["role"] == "event"]
check("the chat notes the pick", any("Helper for this chat: Claude Code (Opus 5)" in t for t in evs))
call(f"/chats/{cid3}/settings", {"helper": "agent:antigravity"})  # not signed in here
m = turn(cid3, "LEAN")
check("a pick that isn't ready: nothing is handed off",
      "No delegate tool offered" in last_text(m) and json.loads(sh("tail -1 /tmp/mock_agentd.jsonl")) == task)
call(f"/chats/{cid3}/settings", {"helper": "groq:mock-helper"})
call(f"/chats/{cid3}/settings", {"provider": "groq", "model": "mock-helper"})  # a cloud lead can't use API helpers
check("switching to a cloud lead drops an API pick", call(f"/chats/{cid3}/helpers")["helper"] == "")

# 6c. a flag keeps what the model was doing when it was stopped (for the user; no model is sent it)
flags = []
for c in call("/chats")["chats"]:
    if c.get("parent") == cid and "Claude Code" in str(c.get("title")):
        flags += [x["content"] for x in call(f"/chats/{c['id']}")["messages"] if x["role"] == "event" and x["content"].get("kind") == "refusal"]
check("a flagged helper's thinking is kept on its flag", any("MARKER-FLAG-THINK" in (f.get("partial") or {}).get("reasoning", "") for f in flags))


def edit_turn(c, mid, text):
    n0 = len(call(f"/chats/{c}")["messages"])
    call(f"/chats/{c}/edit", {"message_id": mid, "text": text})
    follow(c)
    return [m for m in call(f"/chats/{c}")["messages"] if not m.get("gone")][-max(1, len(call(f"/chats/{c}")["messages"]) - n0):]


def user_msg(c, text):
    return next(x for x in call(f"/chats/{c}")["messages"] if x["role"] == "user" and x["content"].get("text") == text and not x.get("gone"))


# 6d. edit an earlier message and send it again: the rest is folded away as a record, and no model sees it again
ce = call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["findings"]})["id"]
turn(ce, "FIRST-ONE")
turn(ce, "SECOND-ONE")
edit_turn(ce, user_msg(ce, "SECOND-ONE")["id"], "EDITED-ONE")
users = json.loads(sh("tail -1 /tmp/mock_local.jsonl")).get("users") or []
check("after an edit the model gets the edited message, not the replaced one",
      len(users) == 2 and "FIRST-ONE" in users[0] and "EDITED-ONE" in users[1] and not any("SECOND-ONE" in u for u in users))
msgs = call(f"/chats/{ce}")["messages"]
check("the replaced message and its reply are kept, folded", sum(1 for x in msgs if x.get("gone")) >= 2
      and any(x.get("gone") and x["role"] == "user" and x["content"].get("text") == "SECOND-ONE" for x in msgs))
gone_id = next(x["id"] for x in msgs if x.get("gone") and x["role"] == "user")
try:
    call(f"/chats/{ce}/edit", {"message_id": gone_id, "text": "AGAIN"})
    check("a replaced message can't be edited again", False)
except urllib.error.HTTPError as e:
    check("a replaced message can't be edited again", e.code == 404)
check("the Timeline records the edit", "Edited an earlier message" in json.dumps(call("/timeline").get("items", [])))

# 6e. Claude Code as the lead: an edit starts a new session, with the chat so far as background; the exact model goes along
cc = call("/chats/new", {"provider": "claude-code", "model": "claude-opus-5", "tools": ["findings"]})["id"]
turn(cc, "SESSIONCHECK one")
m = turn(cc, "SESSIONCHECK two")
check("Claude Code resumes its session on the next turn", "resumed=sess-" in last_text(m))
check("Claude Code gets the exact model picked", json.loads(sh("tail -1 /tmp/mock_agentd.jsonl")).get("model") == "claude-opus-5")
m = edit_turn(cc, user_msg(cc, "SESSIONCHECK two")["id"], "SESSIONCHECK edited")
t = last_text(m)
check("after an edit Claude Code starts a new session with the chat so far", "resumed=none" in t and "earlier_turns_passed=True" in t)
check("a Claude Code turn on the user's sign-in is marked as their plan, not charged",
      any((x.get("usage") or {}).get("via") == "plan" for x in m if x["role"] == "assistant"))
turn(cc, "SESSIONCHECK three")
costs = [x["usage"].get("cost_usd") for x in call(f"/chats/{cc}")["messages"]
         if x["role"] == "assistant" and isinstance(x.get("usage"), dict) and x["usage"].get("session")]
check("each Claude Code turn shows its own cost, not the session's running total", len(costs) >= 2 and costs[-1] == 0.25)

# 6f. Claude Code flagged on one model: the user can continue with Claude Code on another (same session, new model)
cf = call("/chats/new", {"provider": "claude-code", "model": "claude-opus-5-5", "tools": ["findings"]})["id"]
turn(cf, "FLAGME read the firmware")
first = json.loads(sh("tail -1 /tmp/mock_agentd.jsonl"))
call(f"/chats/{cf}/retry", {"provider": "claude-code", "model": "claude-opus-5"})
follow(cf)
again = json.loads(sh("tail -1 /tmp/mock_agentd.jsonl"))
check("after a flag, Claude Code carries on on the model the user picked, in its session",
      first.get("model") == "claude-opus-5-5" and again.get("model") == "claude-opus-5" and bool(again.get("session_id")))
evs = [x["content"].get("text", "") for x in call(f"/chats/{cf}")["messages"] if x["role"] == "event"]
check("the chat records the user's choice", any("You chose to continue with claude-opus-5" in e for e in evs))

# 6b. how long the Jan model thinks: medium unless the chat picks low or high (xhigh); stale levels mean medium
def effort_sent(level):
    c = call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["findings"], **({"effort": level} if level is not None else {})})["id"]
    turn(c, "TOOLS")
    return json.loads(sh("tail -1 /tmp/mock_local.jsonl")).get("kwargs")
check("Jan gets reasoning_effort medium by default", effort_sent(None) == {"reasoning_effort": "medium"})
check("Jan gets low when the chat picks low", effort_sent("low") == {"reasoning_effort": "low"})
check("Jan gets xhigh when the chat picks high (xhigh)", effort_sent("xhigh") == {"reasoning_effort": "xhigh"})
check("a Claude-only level (max) means medium for Jan", effort_sent("max") == {"reasoning_effort": "medium"})
# 6g. llama.cpp's server: thinking levels from the model's own template (Qwen4 has no medium), window from /props
def lcpp_sent(level):
    c = call("/chats/new", {"provider": "llamacpp", "model": "mock-local", "tools": ["findings"], **({"effort": level} if level is not None else {})})["id"]
    turn(c, "TOOLS")
    return c, json.loads(sh("tail -1 /tmp/mock_local.jsonl")).get("kwargs")
lc, kw = lcpp_sent(None)
check("llama.cpp: a Qwen4 template gets high by default (it has no medium)", kw == {"reasoning_effort": "high"})
check("llama.cpp: low stays low", lcpp_sent("low")[1] == {"reasoning_effort": "low"})
check("llama.cpp: high (xhigh) stays xhigh", lcpp_sent("xhigh")[1] == {"reasoning_effort": "xhigh"})
win = sh("cd /app && PYTHONPATH=/app python -c \"import asyncio, context; print(asyncio.run(context.window('llamacpp', 'mock-local')))\"")
check("llama.cpp: the window comes from the server", "(20480, \"llama.cpp's server\")" in win)

call(f"/chats/{cid}/settings", {"effort": "low"})
turn(cid, "TOOLS")
check("changing the chat's thinking level takes effect", json.loads(sh("tail -1 /tmp/mock_local.jsonl")).get("kwargs") == {"reasoning_effort": "low"})

# 7. a cloud lead ignores the switch: the old helper path, full tools
cid2 = call("/chats/new", {"provider": "groq", "model": "mock-helper", "tools": ["findings", "team", "via-helpers"]})["id"]
m = turn(cid2, "TOOLS")
t = last_text(m)
check("cloud lead with the switch still gets its own tools and team__delegate", "findings__record_finding" in t and "team__delegate" in t)

print("\nFAILED:" if fails else "\nALL OK", fails)
