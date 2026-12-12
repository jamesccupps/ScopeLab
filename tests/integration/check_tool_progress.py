"""Throwaway test: tool-input progress, broken tool input, append, the version endpoint and page caching."""
import json
import urllib.request

import lib as L

L.login()


def events(cid, text):
    """Send a message and return every event of the run."""
    L.call(f"/chats/{cid}/send", {"text": text})
    req = urllib.request.Request(f"{L.BASE}/chats/{cid}/events", headers={"X-ScopeLab": "1"})
    out = []
    with L.opener.open(req, timeout=300) as r:
        for raw in r:
            line = raw.decode().strip()
            if line.startswith("data:"):
                ev = json.loads(line[5:])
                out.append(ev)
                if ev["type"] == "done":
                    break
    return out


cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["workbench"]})["id"]

# 1. a big file: progress while the model writes the call, then the call runs
ev = events(cid, "BIGWRITE")
types = [e["type"] for e in ev]
prog = [e for e in ev if e["type"] == "tool_args"]
print("     events:", [t for t in types if t not in ("text", "thinking")][:20], "| progress chars:", [e["chars"] for e in prog])
L.check("progress events arrive while the tool input is written", len(prog) >= 2)
L.check("they grow and come before the call starts",
        all(a["chars"] < b["chars"] for a, b in zip(prog, prog[1:])) and types.index("tool_args") < types.index("tool_start"))
L.check("each carries the latest part of the input", prog and "line" in prog[-1]["tail"])
L.check("the file was written whole", L.sh("wc -c < /workspace/work/default/big/notes.txt").strip() == "15000")

# 2. input that isn't valid JSON: the step still ends on the page, with what the model wrote
ev = events(cid, "BADJSON")
end = [e for e in ev if e["type"] == "tool_end"]
L.check("a broken call still ends on the page (tool_end, error)", end and end[0]["error"] is True)
L.check("the page gets what the model wrote", end and 'print("hi")' in (end[0].get("raw") or ""))
L.check("the error suggests writing in parts with append", end and "append=true" in end[0]["preview"])
msgs = L.call(f"/chats/{cid}")["messages"]
saved = [t for m in msgs if m["role"] == "assistant" for t in (m["content"].get("tool_calls") or []) if t.get("parse_error")]
L.check("the saved call keeps the raw input", saved and 'print("hi")' in saved[-1].get("raw", ""))
L.check("no tool_start for a call that didn't run", "tool_start" not in [e["type"] for e in ev])

# 3. append
r1 = L.last_text(L.turn(cid, 'CALL workbench__write_file {"path": "ap.txt", "content": "first,"}'))
r2 = L.last_text(L.turn(cid, 'CALL workbench__write_file {"path": "ap.txt", "content": "second", "append": true}'))
L.check("append adds to the file", "Added 6 characters" in r2 and "now has 12 bytes" in r2
        and L.sh("cat /workspace/work/default/ap.txt") == "first,second")

# 4. version and caching
v = L.call("/version")["ui"]
with urllib.request.urlopen("http://localhost:3091/") as r:
    html, cc = r.read().decode(), r.headers.get("Cache-Control")
L.check("/api/version names the page's script", v.startswith("assets/index-") and v in html)
L.check("the page is never cached", cc == "no-cache")
with urllib.request.urlopen("http://localhost:3091/" + v) as r:
    L.check("hashed assets are cached for good", "immutable" in (r.headers.get("Cache-Control") or ""))

print("\nFAILED:" if L.fails else "\nALL OK", L.fails)
