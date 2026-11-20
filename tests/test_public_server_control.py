"""No real network, services, credentials or user databases used here."""
import importlib.util
import json
from pathlib import Path

import pytest


@pytest.fixture
def control(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "scripts/public_server.py"
    spec = importlib.util.spec_from_file_location("public_server_control_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name, path in {
        "ROOT": tmp_path, "RUNTIME": tmp_path / ".public-run",
        "STATE": tmp_path / ".public-run/state.json",
        "PREPARED": tmp_path / ".public-run/release.json",
        "STOP": tmp_path / ".public-run/stop.json",
        "PROD_ENV": tmp_path / ".env.prod", "PROD_DATA": tmp_path / "data-prod",
        "PYTHON": tmp_path / "python.exe", "CLOUDFLARED": tmp_path / "cloudflared.exe",
    }.items():
        monkeypatch.setattr(module, name, path)
    module.PYTHON.touch()
    module.CLOUDFLARED.touch()
    for asset in module.ASSETS:
        (tmp_path / asset).mkdir()
        (tmp_path / asset / "asset.txt").write_text("asset", encoding="utf-8")
    return module


def test_prepare_isolated_assets_without_user_data(control):
    (control.ROOT / ".env").write_text(
        'ENV=development\nDATA_DIR=./data-dev\nDEEPSEEK_API_KEY=sk-valid-config-test-key\n'
        'OPENAI_API_KEY=sk-xxx\nINVITE_CODE=synthetic-invite\nLLM_MOCK=true\n'
        'LLM_KEY_MASTER_SECRET=development-only\n', encoding="utf-8"
    )
    (control.ROOT / "data-dev").mkdir()
    (control.ROOT / "data-dev/accounts.db").write_bytes(b"never copy")
    (control.ROOT / "src/private.db").write_bytes(b"never copy")
    result = control.prepare()
    settings = control.read_env(control.PROD_ENV)
    assert settings["ENV"] == "production"
    assert Path(settings["DATA_DIR"]) == control.PROD_DATA
    assert settings["PUBLIC_CHAT_TRANSPORT"] == "polling"
    assert "OPENAI_API_KEY" not in settings
    assert "LLM_MOCK" not in settings
    assert "LLM_KEY_MASTER_SECRET" not in settings
    release = Path(result["release"])
    assert not (release / "data-dev").exists()
    assert not (release / "src/private.db").exists()
    assert sorted(p.relative_to(control.PROD_DATA).as_posix()
                  for p in control.PROD_DATA.rglob('*') if p.is_file()) == ["knowledge_base/asset.txt"]
    assert (control.PROD_DATA / "knowledge_base/asset.txt").read_bytes() == (control.ROOT / "knowledge_base/asset.txt").read_bytes()
    assert not list(control.PROD_DATA.rglob('*.db'))
    assert json.loads((release / "manifest.json").read_text())["files"]


def test_prepare_never_overwrites_existing_production_configuration(control):
    control.prepare()
    original = control.PROD_ENV.read_bytes()
    (control.ROOT / ".env").write_text("INVITE_CODE=changed\n", encoding="utf-8")
    first = control.read_json(control.PREPARED)["release"]
    second = control.prepare()["release"]
    assert first != second
    assert control.PROD_ENV.read_bytes() == original


def test_prepare_rejects_development_data_configuration(control):
    control.PROD_ENV.write_text('ENV=development\nDATA_DIR=./data-dev\n', encoding="utf-8")
    with pytest.raises(RuntimeError, match="production"):
        control.prepare()


def test_child_environment_does_not_inherit_development_secrets(control, monkeypatch):
    control.prepare()
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("DATA_DIR", "data-dev")
    monkeypatch.setenv("LLM_MOCK", "true")
    monkeypatch.setenv("INSECURE_SKIP_VERIFY", "true")
    monkeypatch.setenv("LLM_KEY_MASTER_SECRET", "development-only")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    environment = control.child_environment()
    assert environment["ENV"] == "production"
    assert environment["DATA_DIR"] == str(control.PROD_DATA)
    assert environment["AUTH_ENABLED"] == "true"
    assert "LLM_MOCK" not in environment
    assert "INSECURE_SKIP_VERIFY" not in environment
    assert "LLM_KEY_MASTER_SECRET" not in environment


def test_start_never_kills_unknown_port_owner(control, monkeypatch):
    monkeypatch.setattr(control, "port_open", lambda: True)
    monkeypatch.setattr(control, "spawn", lambda *a, **kw: pytest.fail("must not spawn"))
    with pytest.raises(RuntimeError, match="unmanaged"):
        control.start()


def test_stale_pid_record_is_not_signalled(control, monkeypatch):
    control.write_json(control.STATE, {"run_id": "stale", "supervisor": {"pid": 999}})
    monkeypatch.setattr(control, "identity_matches", lambda _record: False)
    assert control.stop()["status"] == "not_running"
    assert not control.STOP.exists()


def test_status_does_not_advertise_stale_public_url(control, monkeypatch):
    control.write_json(control.STATE, {"status": "running", "public_url": "https://old.trycloudflare.com",
                                      "supervisor": {"pid": 999}})
    monkeypatch.setattr(control, "identity_matches", lambda _record: False)
    status = control.status()
    assert status["status"] == "stopped"
    assert status["public_url"] is None
    assert status["local_ready"] is False
