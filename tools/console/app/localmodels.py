"""Local models: which ones to recommend for this computer, and downloading them into Ollama with one click.

The catalog (models.json, next to this file) names models with their download size and three picks per tier of
graphics memory (everyday, unrestricted, security-tuned). The installer writes what it found about the computer to
state/hardware.json (mounted at /run/seclab/state). Downloads go through Ollama's own API (/api/pull), which takes
library tags and hf.co/<repo>:<quant> GGUFs alike; progress is kept here so the page can show it.
"""

from __future__ import annotations

import asyncio
import json
import os
import pathlib
import re
import time

import httpx2 as httpx

import providers

CATALOG_FILE = pathlib.Path(__file__).with_name("models.json")
HARDWARE_FILE = pathlib.Path(os.environ.get("SCOPELAB_HARDWARE_FILE", "/run/seclab/state/hardware.json"))
# Model names Ollama accepts: library tags (qwen3.8:27b), user/model:tag, or hf.co/<user>/<repo>:<quant>.
NAME_OK = re.compile(r"^(hf\.co/)?[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*){0,2}(:[A-Za-z0-9._-]+)?$")

PULLS: dict[str, dict] = {}  # model name -> {"status", "completed", "total", "error", "done", "started"}


def ollama_base() -> str:
    return providers.PROVIDERS["ollama"]["base"].rstrip("/").removesuffix("/v1")


def catalog() -> dict:
    return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))


def hardware() -> dict | None:
    try:
        return json.loads(HARDWARE_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def fit(size_gb: float, moe: bool, hw: dict | None, headroom: float) -> str:
    """'fits' (all in graphics memory), 'partly' (some in normal memory: slower, fine for mixture-of-experts models),
    'slow' (mostly on the processor) or 'too big'; 'unknown' without hardware information."""
    if not hw:
        return "unknown"
    vram = float(hw.get("model_vram_gb") or 0)
    ram = float(hw.get("ram_gb") or 0)
    if vram and size_gb + headroom <= vram:
        return "fits"
    if size_gb > (vram + ram * 0.6):
        return "too big"
    if vram and (moe or size_gb <= vram * 1.35):
        return "partly"
    return "slow"


def tier_for(gb: float, cat: dict) -> dict:
    return [t for t in cat["tiers"] if gb >= t["min_gb"]][-1]


async def installed() -> tuple[bool, str, list[dict]]:
    """(reachable, version, models in Ollama)."""
    base = ollama_base()
    try:
        async with httpx.AsyncClient(timeout=6) as c:
            v = (await c.get(f"{base}/api/version")).json().get("version", "")
            tags = (await c.get(f"{base}/api/tags")).json().get("models") or []
    except (httpx.HTTPError, ValueError):
        return False, "", []
    return True, v, [{"name": m.get("name") or m.get("model"), "size_gb": round((m.get("size") or 0) / 1e9, 2),
                      "modified": m.get("modified_at", "")} for m in tags]


def _same(a: str, b: str) -> bool:
    """Ollama lists 'qwen3.8:27b' as given; a name without a tag is ':latest'; hf.co names keep their case in the
    repo part but Ollama lowercases some. Compare case-insensitively, with :latest added when missing."""
    norm = lambda n: (n if ":" in n.split("/")[-1] else n + ":latest").lower()
    return norm(a) == norm(b)


async def llamacpp_overview(cat: dict, hw: dict | None) -> dict:
    """The catalog's llama.cpp models, what this computer's llama.cpp server already offers, and for each model the
    files to download and the lines to add to the server's model list (models.ini)."""
    sec = cat.get("llamacpp") or {}
    base = providers.PROVIDERS["llamacpp"]["base"]
    served: dict[str, str] = {}
    reachable = False
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            data = (await c.get(base + "/models")).json().get("data", [])
        reachable = True
        for m in data:
            st = m.get("status")
            served[str(m.get("id"))] = st.get("value", "") if isinstance(st, dict) else "loaded"
    except (httpx.HTTPError, ValueError, AttributeError):
        pass
    vram = float((hw or {}).get("model_vram_gb") or 0)
    ram = float((hw or {}).get("ram_gb") or 0)
    models = []
    for mid, m in (sec.get("models") or {}).items():
        files = [{"name": f["path"].rsplit("/", 1)[-1], "gb": round(f["bytes"] / 1e9, 2), "lora": bool(f.get("lora")),
                  "size": f"{f['bytes'] / 1e9:.2f} GB" if f["bytes"] >= 1e8 else f"{max(1, round(f['bytes'] / 1e6))} MB",
                  "url": f"https://huggingface.co/{f['repo']}/resolve/main/{f['path']}"} for f in m["files"]]
        first = next(f["name"] for f in files if not f["lora"])
        ini = [f"[{mid}]", f"model = <folder>/{first}"] + [f"lora = <folder>/{f['name']}" for f in files if f["lora"]]
        fit_here = ("unknown" if not hw else
                    "partly" if vram >= m["min_vram_gb"] and ram >= m["min_ram_gb"] else "too big")
        models.append({"id": mid, **{k: v for k, v in m.items() if k != "files"}, "files": files, "ini": ini,
                       "fit": fit_here, "on_server": served.get(mid)})
    return {"about": sec.get("about", ""), "tested_on": sec.get("tested_on", ""), "release": sec.get("release", ""),
            "reachable": reachable, "url": base.removesuffix("/v1"), "served": sorted(served), "models": models}


async def overview() -> dict:
    cat = catalog()
    hw = hardware()
    head = float(cat.get("headroom_gb", 1.5))
    ok, version, have = await installed()
    names = [m["name"] for m in have]

    def card(mid: str) -> dict:
        m = cat["models"][mid]
        return {"id": mid, **m, "fit": fit(m["size_gb"], bool(m.get("moe")), hw, head),
                "installed": any(_same(m["ollama"], n) for n in names), "pull": _pull_view(m["ollama"])}

    tier = tier_for(float((hw or {}).get("model_vram_gb") or 0), cat)
    return {
        "hardware": hw, "tier": {"label": tier["label"], "note": tier.get("note", "")},
        "picks": [{"kind": k, "kind_label": cat["kinds"][k]["label"], "about": cat["kinds"][k]["about"], "model": card(mid)}
                  for k, mid in tier["picks"].items()],
        "all": [card(mid) for mid in cat["models"]],
        "kinds": cat["kinds"], "catalog_date": cat.get("updated", ""),
        "ollama": {"reachable": ok, "version": version, "url": ollama_base(), "models": have,
                   "in_container": "//ollama:" in ollama_base()},
        "pulls": {k: _pull_view(k) for k in PULLS},
        "llamacpp": await llamacpp_overview(cat, hw),
    }


def _pull_view(name: str) -> dict | None:
    p = PULLS.get(name)
    if not p:
        return None
    pct = round(100 * p["completed"] / p["total"], 1) if p.get("total") else None
    return {"status": p["status"], "percent": pct, "completed_gb": round(p["completed"] / 1e9, 2),
            "total_gb": round(p["total"] / 1e9, 2) if p.get("total") else None, "error": p["error"], "done": p["done"]}


async def _pull(name: str) -> None:
    p = PULLS[name]
    layers: dict[str, tuple[int, int]] = {}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=None)) as c:
            async with c.stream("POST", f"{ollama_base()}/api/pull", json={"model": name, "stream": True}) as r:
                if r.status_code >= 400:
                    raise RuntimeError((await r.aread()).decode(errors="replace")[:300] or f"HTTP {r.status_code}")
                async for line in r.aiter_lines():
                    if not line.strip():
                        continue
                    ev = json.loads(line)
                    if ev.get("error"):
                        raise RuntimeError(ev["error"])
                    p["status"] = ev.get("status", p["status"])
                    if ev.get("digest") and ev.get("total"):
                        layers[ev["digest"]] = (int(ev.get("completed") or 0), int(ev["total"]))
                        p["completed"] = sum(c for c, _ in layers.values())
                        p["total"] = sum(t for _, t in layers.values())
        p["status"] = "downloaded"
    except Exception as e:  # noqa: BLE001 - shown to the user as is
        p["error"] = str(e) or e.__class__.__name__
        p["status"] = "failed"
    finally:
        p["done"] = True


def start_pull(name: str) -> dict:
    name = name.strip()
    if not NAME_OK.match(name):
        raise ValueError("That isn't a model name Ollama knows how to download (e.g. qwen3.8:27b or hf.co/<user>/<repo>:Q4_K_M).")
    cur = PULLS.get(name)
    if cur and not cur["done"]:
        return _pull_view(name)
    PULLS[name] = {"status": "starting", "completed": 0, "total": 0, "error": "", "done": False, "started": time.time()}
    asyncio.get_running_loop().create_task(_pull(name))
    return _pull_view(name)


async def delete(name: str) -> None:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.request("DELETE", f"{ollama_base()}/api/delete", json={"model": name})
    if r.status_code >= 400:
        raise ValueError(r.text[:300] or f"Ollama said {r.status_code}")
    PULLS.pop(name, None)
