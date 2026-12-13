"""The model catalog (tools/console/app/models.json) and the fit rules behind the Models page and the installers."""
import json
import pathlib

import pytest

import localmodels as lm

CAT = json.loads((pathlib.Path(lm.__file__).with_name("models.json")).read_text(encoding="utf-8"))


def test_every_pick_is_in_the_catalog():
    for t in CAT["tiers"]:
        assert set(t["picks"]) == {"standard", "unrestricted", "security"}, t["label"]
        for kind, mid in t["picks"].items():
            assert mid in CAT["models"], f"{t['label']}: {mid}"
            assert CAT["models"][mid]["kind"] == kind, f"{mid} is listed as {kind}"


def test_tiers_go_up():
    mins = [t["min_gb"] for t in CAT["tiers"]]
    assert mins[0] == 0 and mins == sorted(mins) and len(set(mins)) == len(mins)


@pytest.mark.parametrize("mid", list(CAT["models"]))
def test_models_are_complete_and_downloadable_names(mid):
    m = CAT["models"][mid]
    for key in ("name", "kind", "ollama", "size_gb", "params", "license", "source", "notes"):
        assert m.get(key), f"{mid} has no {key}"
    assert m["kind"] in CAT["kinds"]
    assert lm.NAME_OK.match(m["ollama"]), m["ollama"]
    assert m["source"].startswith("https://")
    assert 0.5 < m["size_gb"] < 200


def test_each_tier_has_an_everyday_pick_that_fits_it():
    head = CAT["headroom_gb"]
    for t in CAT["tiers"][1:]:  # the first tier is "no card": everything is on the processor there
        m = CAT["models"][t["picks"]["standard"]]
        hw = {"model_vram_gb": t["min_gb"], "ram_gb": 32}
        assert lm.fit(m["size_gb"], bool(m.get("moe")), hw, head) in ("fits", "partly"), t["label"]


@pytest.mark.parametrize("size, moe, vram, ram, want", [
    (7.2, False, 12, 32, "fits"),
    (15.1, True, 12, 32, "partly"),     # mixture of experts, part in memory
    (18.4, False, 12, 32, "slow"),      # a dense 27B on 12 GB
    (13.0, False, 12, 32, "partly"),    # slightly over: most of it on the card
    (60.0, False, 12, 32, "too big"),
    (3.3, False, 0, 16, "slow"),        # no graphics card
])
def test_fit(size, moe, vram, ram, want):
    assert lm.fit(size, moe, {"model_vram_gb": vram, "ram_gb": ram}, 1.5) == want


def test_fit_without_hardware_is_unknown():
    assert lm.fit(5, False, None, 1.5) == "unknown"


@pytest.mark.parametrize("gb, label", [(0, "No graphics"), (6, "No graphics"), (8, "8 GB"), (11.9, "8 GB"), (12, "12 GB"), (24, "24 GB"), (80, "32 GB")])
def test_tier_for(gb, label):
    assert lm.tier_for(gb, CAT)["label"].startswith(label)


@pytest.mark.parametrize("name, ok", [
    ("qwen3.8:27b", True), ("gemma4:26b-a4b-it-qat", True), ("library/qwen3.5", True),
    ("hf.co/bartowski/xtools-at_Qwensploit-V2-27B-CyberSecurity-Qwen3.8-GGUF:Q4_K_M", True),
    ("qwen; rm -rf /", False), ("../etc/passwd", False), ("a b", False), ("", False), ("hf.co/x/y/z/w:q", False),
])
def test_model_names_ollama_accepts(name, ok):
    assert bool(lm.NAME_OK.match(name)) is ok


def test_installed_names_compare_like_ollama():
    assert lm._same("qwen3.5", "qwen3.5:latest")
    assert lm._same("hf.co/HauhauCS/Gemma4:IQ4_XS", "hf.co/hauhaucs/gemma4:IQ4_XS")
    assert not lm._same("qwen3.5:4b", "qwen3.5:9b")


def test_each_tier_gives_ollama_room_for_the_lab():
    sizes = [t["ollama_context"] for t in CAT["tiers"]]
    assert all(s >= 8192 for s in sizes), "the lab's instructions and tools alone take about 6K tokens"
    assert sizes == sorted(sizes)


@pytest.mark.parametrize("mid", list(CAT.get("llamacpp", {}).get("models", {})))
def test_llamacpp_models_are_complete(mid):
    m = CAT["llamacpp"]["models"][mid]
    for key in ("name", "kind", "params", "license", "source", "notes", "measured", "files", "min_vram_gb", "min_ram_gb"):
        assert m.get(key), f"{mid} has no {key}"
    assert m["kind"] in CAT["kinds"] and m["source"].startswith("https://huggingface.co/")
    models = [f for f in m["files"] if not f.get("lora")]
    assert models and models[0]["path"].endswith("-00001-of-00002.gguf") or len(models) == 1
    assert all(f["path"].endswith(".gguf") and f["bytes"] > 1_000_000 and "/" in f["repo"] for f in m["files"])
    assert abs(m["size_gb"] - sum(f["bytes"] for f in m["files"]) / 1e9) < 0.01


def test_llamacpp_overview_gives_files_and_ini_lines():
    import asyncio
    lc = asyncio.run(lm.llamacpp_overview(CAT, {"model_vram_gb": 12, "ram_gb": 32}))
    m = next(x for x in lc["models"] if x["id"] == "qwen4-35b-a3b-uncensored")
    assert m["ini"][0] == "[qwen4-35b-a3b-uncensored]" and m["ini"][1].endswith("-00001-of-00002.gguf")
    assert any(line.startswith("lora = <folder>/") for line in m["ini"])
    assert all(f["url"].startswith("https://huggingface.co/AtomicChat/") for f in m["files"])
    assert m["fit"] == "partly"
    small = asyncio.run(lm.llamacpp_overview(CAT, {"model_vram_gb": 8, "ram_gb": 16}))
    assert all(x["fit"] == "too big" for x in small["models"])
