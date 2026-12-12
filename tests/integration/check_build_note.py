"""Throwaway test: the "Building things" note reaches every kind of model, with the test routes for the chat's tools,
added when a message is sent (so chats made before the change get it too)."""
import json
import subprocess

import lib as L

L.login()
L.call("/providers/claude-code/key", {"key": "test-not-a-real-token"})
L.call("/providers/google/key", {"key": "test-not-a-real-gemini"})
NOTE = "## Building things"


def logged(name):
    out = L.sh(f"cat /tmp/{name}.jsonl 2>/dev/null")
    return [json.loads(x) for x in out.splitlines() if x.strip()]


def stored_system(cid):
    code = ("import sqlite3,sys; c=sqlite3.connect('file:/data/findings.db?mode=ro', uri=True); "
            f"print(c.execute('SELECT system FROM chats WHERE id=?', ('{cid}',)).fetchone()[0])")
    return subprocess.run(["docker", "exec", L.N, "python", "-c", code], capture_output=True, text=True).stdout


def section(system):
    i = system.find(NOTE)
    if i < 0:
        return ""
    j = system.find("\n## ", i + 5)
    return system[i:] if j < 0 else system[i:j]


# A. a local chat with the workbench only
cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["workbench"]})["id"]
L.turn(cid, "TOOLS")
sysA = logged("mock_local")[-1]["system"]
a = section(sysA)
print("\n--- the note (workbench only) ---\n" + a + "\n---")
L.check("A: local chat gets the note", bool(a))
L.check("A: says build the complete thing, no toy", "not a simplified demo or a toy version" in a)
L.check("A: workbench and real files offered", "in the workbench (offline)" in a and "on real files in /workspace" in a)
L.check("A: no Kali/Burp/sandbox lines without those tools", "Kali" not in a and "Burp" not in a and "sandbox VM" not in a)
L.check("A: scope rule without findings = ask the user", "for one that isn't, ask the user and wait" in a)
L.check("A: say what wasn't tested, and declines out loud", "what wasn't tested" in a and "quietly making it smaller" in a)
L.check("A: added at send time (not stored), so older chats get it", NOTE not in stored_system(cid))

# B. every testing route
cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local",
                            "tools": ["kali", "kali-lan", "findings", "burp", "sandbox", "workbench", "workspace"]})["id"]
L.turn(cid, "TOOLS")
b = section(logged("mock_local")[-1]["system"])
L.check("B: Kali tools for in-scope targets", "in the user's scope with the Kali tools" in b)
L.check("B: Burp and the sandbox VM", "through Burp" in b and "isolated sandbox VM" in b)
L.check("B: scope_request when findings is on", "ask the user with scope_request and wait" in b)
L.check("B: real targets come before own sandboxes", b.find("Kali tools") < b.find("in the workbench"))

# C. nothing that runs code (web only; an empty list at /chats/new means the default tools)
cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["web"]})["id"]
L.turn(cid, "TOOLS")
c = section(logged("mock_local")[-1]["system"])
L.check("C: web only -> note says it's untested", "Nothing can be run in this chat" in c and "Test it for real" not in c)

# D. tools through helpers: the lead's note, then a Gemini CLI and a Claude Code hand-off
cid = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["findings", "web", "team", "via-helpers"]})["id"]
n_agent = len(logged("mock_agentd"))
msgs = L.turn(cid, "LEANGEM")
sysD = logged("mock_local")[-1]["system"]
d = section(sysD)
L.check("D: lean lead tests through a helper", "through a helper (team__delegate)" in d and "coding agent's own shell" in d)
L.check("D: helper rules still follow the note", sysD.find(NOTE) < sysD.find("## Tools through helpers"))
runs = logged("mock_agentd")[n_agent:]
gem = [r for r in runs if r.get("agent") == "gemini-cli"]
L.check("D: Gemini CLI got the note with its task", bool(gem) and NOTE in gem[-1]["task"] and "in your own shell (offline)" in gem[-1]["task"])
L.check("D: ...and no extra_context (agentd ignores it for Gemini)", bool(gem) and not gem[-1].get("extra_context"))
subs = [x for x in L.call("/chats")["chats"] if x.get("parent") == cid]
shown = [m for s in subs for m in L.call(f"/chats/{s['id']}")["messages"] if m["role"] == "user"]
L.check("D: the note isn't shown in the helper's sub-chat", bool(shown) and all(NOTE not in (m["content"].get("text") or "") for m in shown))
n_agent = len(logged("mock_agentd"))
L.turn(cid, "LEAN")
cc = [r for r in logged("mock_agentd")[n_agent:] if r.get("agent") == "claude-code"]
L.check("D: Claude Code helper got it as added instructions",
        bool(cc) and NOTE in (cc[-1].get("extra_context") or "") and NOTE not in cc[-1]["task"])

# E. Claude Code as the lead
cid = L.call("/chats/new", {"provider": "claude-code", "model": "default", "tools": ["findings", "kali"]})["id"]
n_agent = len(logged("mock_agentd"))
L.turn(cid, "hello")
lead = [r for r in logged("mock_agentd")[n_agent:] if r.get("role") == "lead"]
ex = lead[-1].get("extra_context", "") if lead else ""
L.check("E: Claude Code lead gets the note", NOTE in ex and "in your own shell (offline)" in ex and "Kali tools" in ex)
L.check("E: ...after its chat details", "## This chat" in ex and ex.find("## This chat") < ex.find(NOTE))

# F. a cloud (API) model
cid = L.call("/chats/new", {"provider": "groq", "model": "mock-helper", "tools": ["workbench"]})["id"]
L.turn(cid, "TOOLS")
f = section(logged("mock_api")[-1]["system"])
L.check("F: API model gets the note", "in the workbench (offline)" in f)

print("\nALL OK" if not L.fails else f"\nFAILED: {L.fails}")
