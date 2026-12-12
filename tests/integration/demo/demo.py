"""Sets up the made-up demo project the guide's screenshots show, on a throwaway console started with
`DEMO=1 PARTS_ENV=... tests/integration/stack.sh` (demo.sh does both). A project for a lab camera, a chat with a
local model that surveys it (scripted by demo/mock_ollama_demo.py; the Kali tools are demo/mock_kali.py), and the
findings it records. Then take the screenshots at http://127.0.0.1:3091 (passphrase scopelab-test-only-0011)."""
import json
import pathlib
import sys
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import lib as L  # noqa: E402

L.login()
L.call("/projects/active", {"name": "lab-camera", "description": "Network camera on the lab VLAN: what it runs and what's exposed"})
cid = L.call("/chats/new", {"provider": "ollama", "model": "gemma4:12b-it-qat",
                            "tools": ["kali", "findings", "web", "workbench", "workspace"]})["id"]
L.call(f"/chats/{cid}/send", {"text": "This is my camera at 192.168.50.20. Find out what it is and what it runs, and whether "
                                      "anything is exposed or weak. Don't change anything on it."})
req = urllib.request.Request(f"{L.BASE}/chats/{cid}/events", headers={"X-ScopeLab": "1"})
with L.opener.open(req, timeout=300) as r:
    for raw in r:
        line = raw.decode().strip()
        if line.startswith("data:") and json.loads(line[5:]).get("type") == "done":
            break
c = L.call(f"/chats/{cid}")
tools = [t["name"] for m in c["messages"] if m["role"] == "assistant" for t in m["content"].get("tool_calls", [])]
errors = [r["name"] for m in c["messages"] if m["role"] == "tool" for r in m["content"]["results"] if r["is_error"]]
print("chat", cid, "| tool calls:", len(tools), "| errors:", errors or "none")
print("findings:", [(f["severity"], f["title"]) for f in L.call("/findings")["findings"]])
print(f"open http://127.0.0.1:3091/#/chat/{cid}")
