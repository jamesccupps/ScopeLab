"""Shared helpers for the throwaway console tests."""
import http.cookiejar
import json
import subprocess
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



def login():
    try:
        call("/auth/setup", {"passphrase": "scopelab-test-only-0011"})
    except Exception:
        call("/auth/login", {"passphrase": "scopelab-test-only-0011"})
    call("/providers/groq/key", {"key": "test-not-a-real-key"})
    call("/providers/claude-code/key", {"key": "test-not-a-real-token"})
