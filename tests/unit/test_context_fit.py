"""Small local context windows: the reply reserve scales with the window, and a chat's tool sources are fitted to it
(the instructions plus tool descriptions have to leave room for a conversation)."""
import chat
import context

# About what each source's descriptions really cost (measured on a full lab, 2026-12-12), and the instructions.
COSTS = {"kali": 3600, "kali-lan": 3750, "findings": 3050, "web": 900, "workbench": 500, "workspace": 350,
         "ghidra": 2750, "sandbox": 300, "burp": 2250}
SYSTEM = "x" * int(3800 * context.CHARS_PER_TOKEN)
DEFAULT = ["kali", "findings", "web", "workbench", "workspace", "team"]


def tools_for(sources):
    out = []
    for s in sources:
        if s in COSTS:
            out.append({"name": f"{s}__tool", "server": s, "description": "d" * int(COSTS[s] * context.CHARS_PER_TOKEN)})
    out.append({"name": "team__delegate", "description": "helpers"})
    return out


def test_reply_reserve_scales_with_small_windows():
    assert context.reply_reserve(8192) == 2048
    assert context.reply_reserve(16384) == context.REPLY_RESERVE == 4096
    assert context.reply_reserve(65536) == 4096
    assert context.reply_reserve(2048) == 1024


def test_big_window_keeps_every_source():
    assert chat.fit_sources(SYSTEM, tools_for(DEFAULT), DEFAULT, 65536) == DEFAULT
    assert chat.fit_sources(SYSTEM, tools_for(DEFAULT), DEFAULT, 32768) == DEFAULT


def test_16k_keeps_the_workbench_and_kali():
    kept = chat.fit_sources(SYSTEM, tools_for(DEFAULT), DEFAULT, 16384)
    assert kept == ["kali", "workbench", "team"]  # the chat's own order; helpers always stay


def test_what_is_kept_leaves_room_before_compaction():
    for win in (16384, 24576, 32768):
        kept = chat.fit_sources(SYSTEM, tools_for(DEFAULT), DEFAULT, win)
        fixed = context.estimate(SYSTEM, [], tools_for(kept))
        assert fixed + chat.FIT_ROOM <= (win - context.reply_reserve(win)) * context.COMPACT_AT


def test_a_tiny_window_still_keeps_one_source():
    assert chat.fit_sources(SYSTEM, tools_for(DEFAULT), DEFAULT, 8192) == ["workbench", "team"]
    assert chat.fit_sources(SYSTEM, tools_for(["kali", "findings"]), ["kali", "findings"], 4096) == ["kali"]


def test_every_default_source_has_a_place_in_the_fit_order():
    import toolbridge
    missing = [s for s in toolbridge.DEFAULT_SOURCES if s not in chat.FIT_ORDER and s != "team"]
    assert not missing, missing
