"""Controller state guards compose with an already-issued stop and exit records.

Only synthetic local files and fake identities; no subprocess or network calls.
The same cases run against the deployed round78 source and the round79 candidate.
"""
from copy import deepcopy
import importlib.util
from itertools import count
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def control(tmp_path, monkeypatch):
    path = Path(os.environ.get(
        "LOOP79_CONTROL_PATH",
        str(Path(__file__).resolve().parents[1] / "scripts/public_server.py"),
    )).resolve()
    spec = importlib.util.spec_from_file_location("public_state_integration79", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    runtime = tmp_path / ".public-run"
    runtime.mkdir()
    for name, value in {
        "ROOT": tmp_path, "RUNTIME": runtime, "STATE": runtime / "state.json",
        "STOP": runtime / "stop.json", "PREPARED": runtime / "release.json",
        "PROD_ENV": tmp_path / ".env.prod", "PROD_DATA": tmp_path / "data-prod",
        "TUNNEL_CONFIG": runtime / "cloudflared-config.yml",
    }.items():
        monkeypatch.setattr(module, name, value)
    return module


def identity(pid):
    return {"pid": pid, "created": "synthetic-" + str(pid), "exe": "C:/synthetic/app.exe"}


def running():
    return {
        "run_id": "round79-synthetic-run", "status": "running",
        "supervisor": identity(101), "server": identity(102), "tunnel": identity(103),
        "public_url": "https://synthetic.invalid", "restarts": {"server": 1, "tunnel": 0},
    }


@pytest.mark.parametrize("raw", [b'{"synthetic-private-key":', b"\0" * 17, b"[]"],
                         ids=["truncated", "nul", "wrong-shape"])
@pytest.mark.parametrize("entry", ["direct", "cli"])
def test_state_becomes_unknown_after_app_stop_does_not_claim_no_action(
        control, monkeypatch, capsys, raw, entry):
    original = running()
    control.STATE.write_text(json.dumps(original), encoding="utf-8")
    stopped, probes = [], []

    def probe(value):
        assert not stopped, "Unknown post-stop state triggered an additional identity probe"
        probes.append(deepcopy(value))
        return True

    def stop_app(value):
        stopped.append(deepcopy(value))
        assert len(stopped) == 1
        control.STATE.write_bytes(raw)

    def forbidden(*args, **kwargs):
        pytest.fail("Unknown post-stop state triggered a control action, write or live probe")

    monkeypatch.setattr(control, "identity_matches", probe)
    monkeypatch.setattr(control, "stop_owned_app", stop_app)
    for name in ("spawn", "start", "stop", "stop_child", "ready", "port_open",
                 "child_environment", "write_json"):
        monkeypatch.setattr(control, name, forbidden)
    ticks = count()
    monkeypatch.setattr(control, "time", SimpleNamespace(
        monotonic=lambda: next(ticks) / 10, sleep=forbidden))

    if entry == "direct":
        with pytest.raises(RuntimeError) as caught:
            control.restart_app(timeout_seconds=1)
        assert getattr(caught.value, "code", None) == "PUBLIC_STATE_UNAVAILABLE"
        message = str(caught.value)
        assert capsys.readouterr().out == ""
    else:
        monkeypatch.setattr(control.sys, "argv", [control.__file__, "restart-app", "--ready-timeout", "1"])
        assert control.main() == 1
        output = capsys.readouterr()
        assert output.out == ""
        message = output.err
    assert "PUBLIC_STATE_UNAVAILABLE" in message
    assert "Runtime state cannot be verified." in message
    assert "no control action" not in message.lower()
    assert "nothing was stopped" not in message.lower()
    assert "synthetic-private-key" not in message and str(control.STATE) not in message
    assert stopped == [original["server"]]
    assert probes == [original["supervisor"], original["tunnel"]]
    assert control.STATE.read_bytes() == raw
    assert sorted(p.name for p in control.RUNTIME.iterdir()) == ["state.json"]


def test_exit_record_fsync_failure_keeps_old_state_and_emits_no_success_log(
        control, monkeypatch, capsys):
    previous = b'{"run_id":"round79-synthetic-run","last_app_exit":{"exit_code":0}}'
    control.STATE.write_bytes(previous)
    state = {"run_id": "round79-synthetic-run"}
    sync_calls = []
    error = OSError("synthetic fsync failure")

    def fail_sync(fd):
        sync_calls.append(fd)
        raise error

    monkeypatch.setattr(control.os, "fsync", fail_sync)
    monkeypatch.setattr(Path, "replace", lambda *args: pytest.fail("Unsynced observation replaced state"))
    with pytest.raises(OSError) as caught:
        control.record_app_exit(state, SimpleNamespace(pid=102), exit_code=9,
                                phase="runtime", launch_attempt=2)
    assert caught.value is error and len(sync_calls) == 1
    assert control.STATE.read_bytes() == previous
    assert not list(control.RUNTIME.glob("*.tmp"))
    assert capsys.readouterr().out == ""


def test_synced_exit_record_and_later_corruption_preserve_unknown_status_contract(
        control, monkeypatch, capsys):
    state = running()
    control.STATE.write_text(json.dumps(state), encoding="utf-8")
    real_sync = control.os.fsync
    sync_calls = []

    def sync(fd):
        sync_calls.append(fd)
        real_sync(fd)

    monkeypatch.setattr(control.os, "fsync", sync)
    control.record_app_exit(state, SimpleNamespace(pid=102), exit_code=7,
                            phase="runtime", launch_attempt=2)
    stored = control.read_json(control.STATE)
    event = json.loads(capsys.readouterr().out)
    assert len(sync_calls) == 1
    assert stored["last_app_exit"] == event
    assert event["exit_code"] == 7 and event["reason"] == "observed_exit"
    assert event["stop_requested"] is False
    assert all(stored[key] == value for key, value in running().items())

    raw = b"\0" * 13
    control.STATE.write_bytes(raw)
    def forbidden(*args, **kwargs):
        pytest.fail("Corrupted exit state triggered a live probe or repair")
    for name in ("identity_matches", "ready", "port_open", "write_json"):
        monkeypatch.setattr(control, name, forbidden)
    assert control.status() == {
        "status": "state_unavailable", "state_error": "PUBLIC_STATE_UNAVAILABLE",
        "supervisor_alive": None, "local_ready": None, "public_url": None,
    }
    assert control.STATE.read_bytes() == raw and len(sync_calls) == 1


def test_deep_json_is_fixed_unknown_without_probes_or_repair(control, monkeypatch):
    raw = (b'{"value":' + b'[' * 5000 + b'0' + b']' * 5000 + b'}')
    control.STATE.write_bytes(raw)
    # Depth limits vary by Python JSON implementation. Inject its documented
    # failure class, rather than assuming a particular nesting cutoff.
    def recursion_failure(text):
        assert text.encode('utf-8') == raw
        raise RecursionError('synthetic parser depth failure')
    monkeypatch.setattr(control, 'json', SimpleNamespace(loads=recursion_failure))
    def forbidden(*args, **kwargs):
        pytest.fail('Unparseable nested state reached a control action or probe')
    for name in ('identity_matches','ready','port_open','spawn','write_json'):
        monkeypatch.setattr(control,name,forbidden)
    assert control.status() == {
        'status':'state_unavailable','state_error':'PUBLIC_STATE_UNAVAILABLE',
        'supervisor_alive':None,'local_ready':None,'public_url':None}
    assert control.STATE.read_bytes() == raw
    assert sorted(p.name for p in control.RUNTIME.iterdir()) == ['state.json']
