"""Fail-closed boundaries for legacy tool validation and plugin registration."""
from pathlib import Path

import pytest

from agent.tools.registry import ToolRegistry
from plugin_system import loader


class _Tool:
    def __init__(self, name="demo", decision=True):
        self.name = name
        self.description = "synthetic"
        self.parameters = [{"name": "value", "required": True}]
        self.decision = decision

    def validate(self, **kwargs):
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


def test_custom_validation_false_cannot_pass_when_required_field_present():
    registry = ToolRegistry()
    registry.register(_Tool(decision=False))
    accepted, reason = registry.validate_tool("demo", value="present")
    assert accepted is False and reason == "工具参数未通过校验"
    assert registry.validate_tool("demo")[0] is False


def test_validation_exception_fails_closed_without_leaking_exception_text():
    registry = ToolRegistry()
    registry.register(_Tool(decision=RuntimeError("secret-value")))
    accepted, reason = registry.validate_tool("demo", value=1)
    assert accepted is False and "secret-value" not in reason


def test_plugin_cannot_replace_core_tool_or_publish_unauthenticated_route():
    tools = ToolRegistry()
    core = _Tool("core")
    tools.register(core)

    class _Routes:
        def __init__(self):
            self.calls = []

        def add_route(self, *args, **kwargs):
            self.calls.append((args, kwargs))

    routes = _Routes()
    api = loader.PluginAPI(tool_registry=tools, router_registry=routes)
    with pytest.raises(ValueError, match="冲突"):
        api.register_tool(_Tool("core"))
    assert tools.get("core") is core
    with pytest.raises(ValueError, match="必须鉴权"):
        api.add_route("GET", "/api/public", lambda _: None, auth_required=False)
    assert routes.calls == []
    api.add_route("GET", "/api/private", lambda _: None)
    assert routes.calls[0][1]["auth_required"] is True


def test_plugin_discovery_does_not_import_process_cwd(tmp_path, monkeypatch):
    project = tmp_path / "isolated"
    source = project / "src" / "plugin_system" / "loader.py"
    source.parent.mkdir(parents=True)
    source.write_text("", encoding="utf-8")
    attacker = tmp_path / "outside"
    (attacker / "plugins").mkdir(parents=True)
    (attacker / "plugins" / "injected.py").write_text("raise RuntimeError('secret-value')")
    monkeypatch.chdir(attacker)
    monkeypatch.setattr(loader, "__file__", str(source))
    assert loader._find_plugins_dir() is None


def test_plugin_exception_text_not_returned_or_logged(tmp_path, monkeypatch, caplog):
    directory = tmp_path / "plugins"
    directory.mkdir()
    (directory / "faulty.py").write_text("raise RuntimeError('secret-value')", encoding="utf-8")
    monkeypatch.setattr(loader, "_find_plugins_dir", lambda: directory)
    result = loader.load_plugins(loader.PluginAPI())
    assert result["loaded"] == []
    assert result["errors"] == ["faulty: RuntimeError"]
    assert "secret-value" not in caplog.text
