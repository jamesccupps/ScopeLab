"""LibreChat's config: the template keeps only the parts this lab has."""
import pathlib

import pytest

import sync_context as sc

ROOT = pathlib.Path(__file__).resolve().parents[2]
TEMPLATE = (ROOT / "librechat.template.yaml").read_text(encoding="utf-8")


def test_minimal_lab_leaves_out_optional_parts():
    out = sc.render_template(TEMPLATE, {"worker": False, "ghidra": False, "sandbox": False}, "")
    for gone in ("scopelab-kali-lan", "scopelab-ghidra", "scopelab-sandbox", "{{LAN_WORKER}}", "# @if", "# @end", "#!"):
        assert gone not in out
    assert "scopelab-kali:" in out and "scopelab-findings:" in out


def test_full_lab_keeps_them_with_the_worker_address():
    out = sc.render_template(TEMPLATE, {"worker": True, "ghidra": True, "sandbox": True}, "10.251.0.10")
    assert "url: http://10.251.0.10:8101/mcp" in out and "'10.251.0.10:8101'" in out
    assert "scopelab-ghidra:" in out and "scopelab-sandbox:" in out


def test_unbalanced_blocks_are_refused():
    with pytest.raises(ValueError):
        sc.render_template("# @if worker\nx\n", {"worker": True}, "")
    with pytest.raises(ValueError):
        sc.render_template("x\n# @end\n", {}, "")


def test_rendered_config_is_valid_yaml(tmp_path):
    yaml = pytest.importorskip("yaml")
    (tmp_path / "context").mkdir()
    (tmp_path / "context" / "SCOPELAB.md").write_text("# context\nhello\n", encoding="utf-8")
    (tmp_path / "librechat.template.yaml").write_text(TEMPLATE, encoding="utf-8")
    (tmp_path / ".env").write_text("COMPOSE_PROFILES=ghidra\nSCOPELAB_LAN_WORKER=\n", encoding="utf-8")
    data = yaml.safe_load(sc.build(tmp_path))
    assert "scopelab-ghidra" in data["mcpServers"] and "scopelab-kali-lan" not in data["mcpServers"]
    assert [s["name"] for s in data["modelSpecs"]["list"]][:2] == ["scopelab-claude-opus", "scopelab-claude-sonnet"]
    assert data["modelSpecs"]["list"][0]["preset"]["promptPrefix"].startswith("# context")
