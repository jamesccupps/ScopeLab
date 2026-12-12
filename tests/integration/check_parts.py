"""Throwaway test: optional parts. `py parts_test.py full` on a console started with every part set up;
`py parts_test.py minimal` on one with none (no worker, no Ghidra profile, no sandbox key)."""
import sys

import lib as L

mode = sys.argv[1]
L.login()
cfg = L.call("/config")
print("config:", {k: cfg[k] for k in ("host_dir", "profiles", "off")})
chat = L.call("/chats/new", {"provider": "jan", "model": "mock-local"})
tools = L.call(f"/chats/{chat['id']}")["chat"]["tools"] if "chat" in L.call(f"/chats/{chat['id']}") else None
if tools is None:
    tools = L.call(f"/chats/{chat['id']}").get("tools")
print("new chat's tools:", tools)
if mode == "full":
    L.check("full: nothing is left out", cfg["off"] == {})
    L.check("full: profiles reach the console", set(cfg["profiles"]) >= {"agents", "ghidra"})
    L.check("full: host folder reaches the page", cfg["host_dir"] == "C:\\ScopeLab-test")
    L.check("full: new chats get the worker, Ghidra and the sandbox", {"kali-lan", "ghidra", "sandbox"} <= set(tools))
else:
    L.check("minimal: worker, Ghidra and sandbox are off", set(cfg["off"]) == {"kali-lan", "ghidra", "sandbox"})
    L.check("minimal: each says why", all(v for v in cfg["off"].values()))
    L.check("minimal: new chats leave them out", not ({"kali-lan", "ghidra", "sandbox"} & set(tools)))
    L.check("minimal: the core parts are on", {"kali", "findings", "web", "workbench"} <= set(tools))
    # an old chat that lists them anyway: the model is offered none of their tools and the note doesn't mention them
    old = L.call("/chats/new", {"provider": "jan", "model": "mock-local", "tools": ["kali-lan", "ghidra", "sandbox", "web"]})["id"]
    L.turn(old, "TOOLS")
    sent = [x for x in L.sh("cat /tmp/mock_local.jsonl").splitlines() if x.strip()][-1]
    import json
    j = json.loads(sent)
    L.check("minimal: no tools offered from parts that aren't there",
            not any(t.startswith(("kali-lan__", "ghidra__", "sandbox__")) for t in j["tools"]))
    chat_part = j["system"].split("## This chat", 1)[1]
    note = chat_part.split("## Building things", 1)[1] if "## Building things" in chat_part else ""
    L.check("minimal: the build note doesn't offer them", note and "sandbox VM" not in note and "LAN" not in note)
    L.check("minimal: the chat's instructions don't describe them",
            "kali-lan__" not in chat_part and "ghidra__" not in chat_part and "sandbox__" not in chat_part and "workbench__" in chat_part)
print("\nALL OK" if not L.fails else f"\nFAILED: {L.fails}")
