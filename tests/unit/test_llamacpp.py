"""llama.cpp's own server as a local provider: the thinking level sent must be one the model's chat template names
(Qwen4's template stops with an error on 'medium'), and the provider is local, keyless and listed as a helper source."""
import providers

QWEN4 = ("{%- if reasoning_effort is not none and reasoning_effort not in ('xhigh', 'high', 'low', 'off') -%}"
         "{{ raise_exception('Supported efforts are xhigh, high, low and off.') }}{%- endif -%}")
QWEN38 = "{%- set reasoning_effort = reasoning_effort | default('xhigh') %}{%- if reasoning_effort == 'medium' %}..."
QWEN38 += "{%- elif reasoning_effort == 'low' %}...{%- elif reasoning_effort == 'xhigh' %}...{%- endif %}"


def test_qwen4_never_gets_medium():
    assert providers.template_effort(QWEN4, "") == "high"
    assert providers.template_effort(QWEN4, "medium") == "high"
    assert providers.template_effort(QWEN4, "max") == "high"
    assert providers.template_effort(QWEN4, "low") == "low"
    assert providers.template_effort(QWEN4, "xhigh") == "xhigh"


def test_qwen38_keeps_jans_levels():
    assert providers.template_effort(QWEN38, "") == "medium"
    assert providers.template_effort(QWEN38, "low") == "low"
    assert providers.template_effort(QWEN38, "xhigh") == "xhigh"


def test_templates_without_levels_get_none():
    assert providers.template_effort("{{ messages }}", "low") is None
    assert providers.template_effort("", "") is None
    assert providers.template_effort(None, "") is None


def test_provider_is_local_and_keyless():
    p = providers.PROVIDERS["llamacpp"]
    assert p["local"] and not p["needs_key"] and p["kind"] == "openai"
    assert p["base"].endswith("/v1")


def test_window_from_router_launch_args():
    assert providers.ctx_from_args(["llama-server.exe", "--port", "33023", "--ctx-size", "32768", "--parallel", "1"]) == 32768
    assert providers.ctx_from_args(["-c", "8192"]) == 8192
    assert providers.ctx_from_args(["--ctx-size"]) is None
    assert providers.ctx_from_args(None) is None
