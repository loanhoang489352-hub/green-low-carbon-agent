"""Command construction only: no live processes, credentials or runtime writes."""
import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def control(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "scripts/public_server.py"
    spec = importlib.util.spec_from_file_location("public_named_command_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = tmp_path / "cloudflared-config.yml"
    config.write_text("tunnel: synthetic-tunnel\n", encoding="utf-8")
    monkeypatch.setattr(module, "TUNNEL_CONFIG", config)
    monkeypatch.setattr(module, "CLOUDFLARED", tmp_path / "cloudflared.exe")
    for name in ("spawn", "prepare", "deploy", "start", "stop", "run"):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, lambda *a, **kw: pytest.fail("command building must not control runtime"))
    return module


def settings(**changes):
    return {"tunnel_uuid": "synthetic-uuid", "tunnel_name": "synthetic-name",
            "hostname": "example.invalid", **changes}


@pytest.mark.parametrize("protocol", ["auto", "quic", "http2"])
def test_named_tunnel_honors_configured_protocol_before_subcommand(control, protocol):
    command = control.named_tunnel_command(settings(protocol=protocol))
    tunnel_index = command.index("tunnel")
    for flag, value in (("--protocol", protocol), ("--edge-ip-version", "4")):
        index = command.index(flag)
        assert command[index + 1] == value
        assert index + 1 < tunnel_index
    assert command[tunnel_index:] == ["tunnel", "run", "synthetic-uuid"]


def test_named_tunnel_defaults_to_auto_protocol(control):
    command = control.named_tunnel_command(settings())
    assert command[command.index("--protocol") + 1] == "auto"


@pytest.mark.parametrize("protocol", ["tcp", "", None, [], {"name": "http2"}])
def test_named_tunnel_rejects_invalid_protocol_before_runtime_operations(control, protocol):
    with pytest.raises(RuntimeError, match="Invalid tunnel protocol"):
        control.named_tunnel_command(settings(protocol=protocol))


def test_named_tunnel_retains_name_fallback_and_loopback_metrics(control):
    command = control.named_tunnel_command(settings(tunnel_uuid="", protocol="http2"))
    assert command[-1] == "synthetic-name"
    assert command[command.index("--metrics") + 1] == "127.0.0.1:20249"
    assert command[command.index("--config") + 1] == str(control.TUNNEL_CONFIG)


def test_named_tunnel_requires_config_file(control):
    control.TUNNEL_CONFIG.unlink()
    with pytest.raises(RuntimeError, match="Missing .public-run/cloudflared-config"):
        control.named_tunnel_command(settings(protocol="http2"))
