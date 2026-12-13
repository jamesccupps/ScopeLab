"""The chat's Helper menu: helper names and labels, which helpers fit which lead, and that a pick pins every hand-off
(the lead can't send work to another helper, and a pick that isn't ready stops hand-offs instead of switching)."""
import asyncio

import team

READY = ["agent:claude-code", "anthropic:claude-opus-5-5"]


def test_split_and_validate():
    assert team.split_helper("agent:claude-code@claude-opus-5") == ("agent:claude-code", "claude-opus-5")
    assert team.split_helper("anthropic:claude-opus-5-5") == ("anthropic:claude-opus-5-5", "")
    assert team.split_helper("ollama:hf.co/x/y@z:Q4_K_M") == ("ollama:hf.co/x/y@z:Q4_K_M", "")  # only agents take a model
    for ok in ("", "agent:claude-code", "agent:claude-code@claude-opus-5", "anthropic:claude-opus-5-5", "jan:Qwen3.8-27B"):
        assert team.valid_helper(ok), ok
    for bad in ("claude-code", "agent:nope", "agent:claude-code@bad model", "nosuch:model", "claude-code:x", "anthropic:"):
        assert not team.valid_helper(bad), bad


def test_labels():
    assert team.helper_label("agent:claude-code@claude-opus-5") == "Claude Code (Opus 5)"
    assert team.helper_label("agent:claude-code") == "Claude Code"
    assert team.helper_label("anthropic:claude-opus-5-5") == "Opus 5.5 (Anthropic API)"
    assert team.helper_label("jan:Huihui-Qwen3.8-27B") == "Huihui-Qwen3.8-27B (Jan)"
    assert team.helper_label("ollama:hf.co/user/Some-Model-GGUF:Q4_K_M") == "Some-Model-GGUF:Q4_K_M (Ollama)"


def test_menu_offers_claude_code_once_per_model():
    choices = team.helper_choices(["agent:claude-code", "anthropic:claude-opus-5", "jan:m"])
    assert [c["id"] for c in choices] == ["agent:claude-code", "agent:claude-code@claude-opus-5-5",
                                          "agent:claude-code@claude-opus-5", "agent:claude-code@claude-opus-4-8",
                                          "agent:claude-code@claude-sonnet-5-5", "anthropic:claude-opus-5", "jan:m"]
    assert [c["kind"] for c in choices] == ["agent"] * 5 + ["api", "local"]
    assert choices[3]["label"] == "Claude Code (Opus 4.8)"
    assert choices[0]["label"] == "Claude Code (its default model)"


def test_which_helpers_fit_which_lead():
    assert team.helper_mode("jan", ["findings", "via-helpers"]) == "lean"
    assert team.helper_mode("jan", ["findings", "team"]) == ""
    assert team.helper_mode("anthropic", ["findings", "team"]) == "team"
    assert team.helper_mode("anthropic", ["findings"]) == ""
    assert team.helper_mode("claude-code", ["team"]) == ""
    assert team.helper_fits("agent:claude-code@claude-opus-5", "lean") and team.helper_fits("agent:claude-code", "team")
    assert team.helper_fits("anthropic:claude-opus-5-5", "lean") and not team.helper_fits("anthropic:claude-opus-5-5", "team")
    assert team.helper_fits("jan:x", "team") and not team.helper_fits("jan:x", "lean")
    assert team.helper_fits("", "lean") and team.helper_fits("jan:x", "")


def test_a_pick_takes_the_choice_out_of_the_hand_off_tool():
    pinned, problem = team.pinned_helper({"helper": "agent:claude-code@claude-opus-5"}, READY)
    assert pinned == "agent:claude-code@claude-opus-5" and not problem
    d = team.tool_def(READY, ["findings"], lean=True, pinned=pinned)
    props = d["schema"]["properties"]
    # no choice to offer: whatever the lead names, the hand-off goes to the pick (see the next tests)
    assert "enum" not in props["model"] and props["model"]["description"].startswith("Ignored")
    assert props["agent_model"]["description"].startswith("Ignored")
    assert "Claude Code (Opus 5)" in d["description"]
    free = team.tool_def(READY, ["findings"], lean=True)
    assert free["schema"]["properties"]["model"]["enum"] == READY and "agent_model" in free["schema"]["properties"]


def test_a_pick_that_is_not_ready_stops_hand_offs():
    pinned, problem = team.pinned_helper({"helper": "agent:antigravity"}, READY)
    assert pinned == "agent:antigravity" and "isn't ready" in problem
    assert team.pinned_helper({"helper": ""}, READY) == ("", "")
    assert team.pinned_helper({}, READY) == ("", "")
    out, failed = asyncio.run(team.run_helper({"helper": "agent:antigravity"}, {"task": "scan"}, None, READY))
    assert failed and "isn't ready" in out


def test_the_hand_off_goes_to_the_pick_whatever_the_lead_asks(monkeypatch):
    seen = {}

    async def fake_agent(parent, args, parent_run, agent):
        seen.update(agent=agent, model=args.get("agent_model"))
        return "ok", False

    monkeypatch.setattr(team, "run_agent", fake_agent)
    asked = {"task": "scan", "model": "anthropic:claude-opus-5-5", "agent_model": "claude-haiku-5-5"}
    assert asyncio.run(team.run_helper({"helper": "agent:claude-code@claude-opus-5"}, asked, None, READY)) == ("ok", False)
    assert seen == {"agent": "claude-code", "model": "claude-opus-5"}
    # Claude Code on its own default model: the lead can't set one either
    asyncio.run(team.run_helper({"helper": "agent:claude-code"}, {"task": "scan", "agent_model": "x"}, None, READY))
    assert seen == {"agent": "claude-code", "model": ""}
    # no pick: the lead's choice stands
    asyncio.run(team.run_helper({}, {"task": "scan", "model": "agent:claude-code", "agent_model": "claude-sonnet-5-5"}, None, READY))
    assert seen == {"agent": "claude-code", "model": "claude-sonnet-5-5"}


def test_default_helper_setting(monkeypatch):
    monkeypatch.delenv("SCOPELAB_HELPER_MODEL", raising=False)
    assert team.default_helper(READY) == "agent:claude-code"
    monkeypatch.setenv("SCOPELAB_HELPER_MODEL", "anthropic:claude-opus-5-5")
    assert team.default_helper(READY) == "anthropic:claude-opus-5-5"
    monkeypatch.setenv("SCOPELAB_HELPER_MODEL", "agent:claude-code@claude-opus-5")
    assert team.default_helper(READY) == "agent:claude-code@claude-opus-5"
    monkeypatch.setenv("SCOPELAB_HELPER_MODEL", "ollama:not-offered-here")
    assert team.default_helper(READY) == "agent:claude-code"
    monkeypatch.setenv("SCOPELAB_HELPER_MODEL", "")
    assert team.default_helper(READY) == "agent:claude-code"


def test_claude_code_lead_offers_exact_models():
    import providers
    models = asyncio.run(providers.list_models("claude-code"))
    # exact versions first (what the user picks between), Claude Code's own short names still there for older chats
    assert models[:5] == ["claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-5", "claude-haiku-5-5"]
    assert {"opus", "sonnet", "haiku"} <= set(models)
    assert set(team.CLAUDE_CODE_MODELS) <= set(models)  # the Helper menu's Claude Code models work as a lead too
