"""Throwaway test: replies that end early (Jan's request time limit), the automatic carry-on, Stop keeping the
partial step, and the model getting its earlier thinking back."""
import json
import subprocess
import time
import urllib.request

import lib as L

L.login()


def run(cid, text, stop_after_thinking=0, stop_on=""):
    """Send a message; return the run's events. With stop_after_thinking, press Stop after that many thinking events."""
    n0 = len(L.call(f"/chats/{cid}")["messages"])
    L.call(f"/chats/{cid}/send", {"text": text})
    req = urllib.request.Request(f"{L.BASE}/chats/{cid}/events", headers={"X-ScopeLab": "1"})
    out, thinking, stopped = [], 0, False
    with L.opener.open(req, timeout=300) as r:
        for raw in r:
            line = raw.decode().strip()
            if not line.startswith("data:"):
                continue
            ev = json.loads(line[5:])
            out.append(ev)
            if ev["type"] == "thinking":
                thinking += 1
                if stop_after_thinking and thinking >= stop_after_thinking and not stopped:
                    stopped = True
                    L.call(f"/chats/{cid}/stop", {})
            if stop_on and ev["type"] == stop_on and not stopped:
                stopped = True
                time.sleep(1)
                L.call(f"/chats/{cid}/stop", {})
            if ev["type"] == "done":
                break
    msgs = L.call(f"/chats/{cid}")["messages"][n0:]
    print(f"\n>>> {text}")
    for e in out:
        if e["type"] in ("notice", "error", "saved", "tool_end", "tool_start"):
            print("    ", e["type"], (e.get("text") or e.get("preview") or e.get("stop") or "")[:200])
    for m in msgs:
        c = m["content"]
        if m["role"] == "assistant":
            print("   ASSISTANT text:", (c.get("text") or "")[:120], "| cut:", c.get("cut"), "| cut_calls:", c.get("cut_calls"),
                  "| thinking chars:", len(c.get("reasoning") or ""))
        elif m["role"] == "event":
            print("   EVENT:", c.get("kind"), "|", (c.get("text") or "")[:300])
        else:
            print("  ", m["role"])
    return out, msgs


def cuts_logged(cmd):
    raw = L.sh("cat /tmp/mock_cut.jsonl 2>/dev/null")
    return [json.loads(x) for x in raw.splitlines() if x.strip() and json.loads(x)["cmd"] == cmd]


cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["workbench"]})["id"]

# 1. cut after some thinking: saved with a note, then the run carries on and the model gets its thinking back
ev, msgs = run(cid, "CUT")
asst = [m for m in msgs if m["role"] == "assistant"]
evs = [m["content"] for m in msgs if m["role"] == "event"]
L.check("the cut step is saved with its thinking and a cut note",
        asst and asst[0]["content"].get("cut") and "MARKER-THINK-42" in asst[0]["content"].get("reasoning", ""))
L.check("a 'cut' event explains it and says the console carried on",
        any(e.get("kind") == "cut" and "cut off" in e["text"] and "carry on" in e["text"] for e in evs))
L.check("the page is told (notice) and the step is marked saved",
        any(e["type"] == "notice" and "Reply cut off" in e["text"] for e in ev) and
        any(e["type"] == "saved" and e.get("stop") == "cut" for e in ev))
L.check("the next request carried the thinking back plus the carry-on note, and the model answered",
        asst and asst[-1]["content"].get("text") == "CONTINUED got_back=True carry=True")
L.check("no error event", not any(e.get("kind") == "error" for e in evs))

# 2. cut while a tool call was being written: the half call is never run, its card ends
ev, msgs = run(cid, "CUTCALL")
ends = [e for e in ev if e["type"] == "tool_end"]
L.check("the half-written call's card ends as not run", ends and ends[0]["error"] and "cut off" in ends[0]["preview"])
L.check("it never started", not any(e["type"] == "tool_start" for e in ev))
asst = [m for m in msgs if m["role"] == "assistant"]
L.check("the saved step names the unfinished call and has no tool calls",
        asst and asst[0]["content"].get("cut_calls") == ["workbench__run"] and not asst[0]["content"].get("tool_calls"))
L.check("no tool row was needed (nothing pending)", not any(m["role"] == "tool" for m in msgs))
L.check("and it carried on", asst and asst[-1]["content"].get("text", "").startswith("CONTINUED"))

# 3. cut every time: 1 + 2 carry-ons, then it stops and says what to do
ev, msgs = run(cid, "CUTALWAYS")
cut_ev = [m["content"] for m in msgs if m["role"] == "event" and m["content"].get("kind") == "cut"]
L.check("three cuts, then it stops (two automatic carry-ons)", len(cut_ev) == 3 and len(cuts_logged("CUTALWAYS")) == 3)
L.check("the last one tells the user to send a message", cut_ev and "Send a message" in cut_ev[-1]["text"])
L.check("each carry-on request ends with the carry-on note (the first, the user's, doesn't)",
        [c["carry"] for c in cuts_logged("CUTALWAYS")] == [False, True, True])

# 4. a follow-up question: the model sees what it had done before the cut
ev, msgs = run(cid, "ECHO why did you stop?")
txt = [m["content"].get("text") for m in msgs if m["role"] == "assistant"]
L.check("a follow-up sees the cut step's thinking and that it was cut off", txt and "think42=True" in txt[-1] and "cutnote=True" in txt[-1])
L.check("no carry-on note when the user wrote last", "carry" not in (txt[-1] if txt else ""))

# 5. cut before anything arrived: nothing to carry on from, so no retry loop
ev, msgs = run(cid, "CUTEMPTY")
L.check("an empty cut isn't retried", len(cuts_logged("CUTEMPTY")) == 1)
L.check("nothing empty is saved as a reply", not any(m["role"] == "assistant" for m in msgs))
L.check("it says so", any(m["role"] == "event" and m["content"].get("kind") == "cut" and "Send a message" in m["content"]["text"]
                          for m in msgs))

# 6. Stop mid-thinking keeps what it had thought, and the next turn gets it back
ev, msgs = run(cid, "SLOWTHINK", stop_after_thinking=4)
asst = [m for m in msgs if m["role"] == "assistant"]
L.check("Stop saves the partial step", asst and asst[0]["content"].get("cut") == "stopped by the user"
        and "MARKER-STOP-7" in asst[0]["content"].get("reasoning", ""))
L.check("then 'Stopped by you.'", msgs and msgs[-1]["role"] == "event" and msgs[-1]["content"].get("kind") == "stopped")
ev, msgs = run(cid, "ECHO what were you doing?")
txt = [m["content"].get("text") for m in msgs if m["role"] == "assistant"]
L.check("the next turn sees the stopped step's thinking", txt and "stop7=True" in txt[-1])

# 7. Stop during a tool run doesn't save a duplicate partial
ev, msgs = run(cid, 'CALL workbench__run {"command": "sleep 20"}', stop_on="tool_start")
asst = [m for m in msgs if m["role"] == "assistant"]
L.check("Stop while a tool runs: only the saved step, no extra partial", len(asst) == 1 and not asst[0]["content"].get("cut"))

# 8. the Jan wording at its 600-second limit (time faked inside the console, mock stream)
code = r'''
import asyncio, time, types, providers
ticks = iter([1000.0, 1600.4])
providers.time = types.SimpleNamespace(monotonic=lambda: next(ticks, 1600.4), time=time.time, sleep=time.sleep)
async def emit(ev): pass
try:
    asyncio.run(providers.stream_openai("jan", "mock-local", "sys", [{"role": "user", "content": "CUT"}], [], emit))
    print("NO CUT")
except providers.StreamCut as e:
    print(e.why); print(str(e))
'''
r = subprocess.run(["docker", "exec", "-w", "/app", L.N, "python", "-c", code], capture_output=True, text=True)
print(r.stdout, r.stderr[-800:])
L.check("Jan's cut at 10 min names its limit and the Request timeout setting",
        "Jan's 10 min 0 s limit" in r.stdout and "Request timeout" in r.stdout and "3600" in r.stdout)

print("\nFAILS:", L.fails if L.fails else "none")
