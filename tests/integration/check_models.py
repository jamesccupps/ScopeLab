"""Throwaway test: the Models page API (picks for this computer, download progress, delete), the getting-started
counts and the open busy check. tests/integration/run.sh starts the stack with mock_ollama on :1341 and a 12 GB hardware file."""
import json
import time
import urllib.error
import urllib.request

import lib as L

# /api/busy answers without signing in; everything else doesn't.
req = urllib.request.Request(L.BASE + "/busy", headers={"X-ScopeLab": "1"})
with urllib.request.urlopen(req, timeout=10) as r:
    b = json.loads(r.read())
L.check("busy answers without sign-in, counts only", set(b) == {"busy", "what"} and b["busy"] is False)
try:
    urllib.request.urlopen(urllib.request.Request(L.BASE + "/models/local", headers={"X-ScopeLab": "1"}), timeout=10)
    L.check("models page needs sign-in", False)
except urllib.error.HTTPError as e:
    L.check("models page needs sign-in", e.code == 401)

L.login()
gs = L.call("/getting-started")
print("getting-started:", gs)
L.check("getting-started: sees Ollama's model", gs["ollama"] is True and gs["local_models"] == 1)

d = L.call("/models/local")
print("tier:", d["tier"], "| picks:", [(p["kind"], p["model"]["id"], p["model"]["fit"]) for p in d["picks"]])
L.check("12 GB card gets the 12 GB tier", d["tier"]["label"].startswith("12 GB"))
L.check("three picks: everyday, unrestricted, security", [p["kind"] for p in d["picks"]] == ["standard", "unrestricted", "security"])
fits = {m["id"]: m["fit"] for m in d["all"]}
L.check("a 7 GB model fits a 12 GB card", fits["gemma4-12b"] == "fits")
L.check("a 26B mixture of experts runs partly in memory", fits["gemma4-26b-uncensored"] == "partly")
L.check("an 18 GB dense model is slow or partly here", fits["qwensploit-27b"] in ("slow", "partly"))
L.check("Ollama's own models are listed", [m["name"] for m in d["ollama"]["models"]] == ["qwen3.5:4b"])
L.check("an installed catalog model shows as downloaded", next(m for m in d["all"] if m["id"] == "qwen3.5-4b")["installed"])

# a download with progress
tag = next(m for m in d["all"] if m["id"] == "gemma4-12b")["ollama"]
L.call("/models/pull", {"model": tag})
seen = []
for _ in range(40):
    time.sleep(0.4)
    v = L.call("/models/local")["pulls"].get(tag)
    seen.append(v and v["percent"])
    if v and v["done"]:
        break
print("progress seen:", [s for s in seen if s is not None][:12])
L.check("download shows growing progress", any(s and 0 < s < 100 for s in seen))
d = L.call("/models/local")
L.check("download finishes and the model counts as downloaded", next(m for m in d["all"] if m["id"] == "gemma4-12b")["installed"])
# a failing download says why
L.call("/models/pull", {"model": "hf.co/someone/FAILME-GGUF:Q4_K_M"})
for _ in range(30):
    time.sleep(0.4)
    v = L.call("/models/local")["pulls"].get("hf.co/someone/FAILME-GGUF:Q4_K_M")
    if v and v["done"]:
        break
L.check("a failed download shows Ollama's reason", v and v["error"].startswith("pull model manifest"))
# names Ollama couldn't take are refused before anything runs
try:
    L.call("/models/pull", {"model": "qwen; rm -rf /"})
    L.check("odd names are refused", False)
except urllib.error.HTTPError as e:
    L.check("odd names are refused", e.code == 400 and "isn't a model name" in e.read().decode())
# delete
L.call("/models/delete", {"model": tag})
d = L.call("/models/local")
L.check("delete removes it", not next(m for m in d["all"] if m["id"] == "gemma4-12b")["installed"])
print("\nALL OK" if not L.fails else f"\nFAILED: {L.fails}")
