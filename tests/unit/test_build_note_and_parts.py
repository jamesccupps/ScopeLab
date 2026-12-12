"""The "Building things" note every turn gets, and which optional parts count as set up."""
import importlib

import pytest

import chat
import toolbridge


def section(text):
    return text.split("## Building things", 1)[1]


def test_note_asks_for_the_real_thing_and_honest_testing():
    n = section(chat.build_note(["workbench"]))
    assert "not a simplified demo or a toy version" in n
    assert "No placeholders, made-up data or stand-in services unless the user asks" in n
    assert "what wasn't tested" in n and "instead of quietly making it smaller" in n


def test_note_lists_only_the_routes_the_chat_has():
    n = section(chat.build_note(["workbench"]))
    assert "in the workbench (offline)" in n and "on real files in /workspace" in n
    assert "Kali tools" not in n and "Burp" not in n and "sandbox VM" not in n
    full = section(chat.build_note(["kali", "kali-lan", "findings", "burp", "sandbox", "workbench", "workspace"]))
    assert "in the user's scope with the Kali tools" in full and "through Burp" in full and "sandbox VM" in full
    assert full.index("Kali tools") < full.index("in the workbench")        # real targets first
    assert "ask the user with scope_request and wait" in full


def test_note_without_anything_to_run():
    n = section(chat.build_note(["web"]))
    assert "Nothing can be run in this chat" in n and "Test it for real" not in n


def test_note_for_helpers_and_agents():
    assert "through a helper (team__delegate)" in chat.build_note(["findings"], lean=True)
    assert "in your own shell (offline)" in chat.build_note([], shell=True)


@pytest.fixture()
def parts(monkeypatch, tmp_path):
    def setup(profiles="", worker="", sandbox=False):
        key = tmp_path / "sandbox_ed25519"
        if sandbox:
            key.write_text("k")
        monkeypatch.setattr(toolbridge, "PROFILES", {p for p in profiles.split(",") if p})
        monkeypatch.setattr(toolbridge, "LAN_WORKER", worker)
        monkeypatch.setattr(toolbridge, "SANDBOX_KEY", key)
        return toolbridge
    return setup


def test_minimal_lab_has_no_worker_ghidra_or_sandbox(parts):
    tb = parts()
    assert tb.set_up(tb.ALL_SOURCES) == [s for s in tb.ALL_SOURCES if s not in ("kali-lan", "ghidra", "sandbox")]
    assert all(tb.not_set_up(s) for s in ("kali-lan", "ghidra", "sandbox"))


def test_full_lab_has_everything(parts):
    tb = parts("agents,ghidra", "10.251.0.10", sandbox=True)
    assert tb.set_up(tb.ALL_SOURCES) == tb.ALL_SOURCES


def test_chat_instructions_describe_only_parts_that_are_there(parts):
    parts()
    text = chat._tool_families()
    assert "kali__" in text and "workbench__" in text
    assert "kali-lan__" not in text and "ghidra__" not in text and "sandbox__" not in text
