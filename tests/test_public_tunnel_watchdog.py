"""Fake clocks and Popen objects only; no live services, network or credentials."""
import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def control():
    script = Path(__file__).resolve().parents[1] / "scripts/public_server.py"
    spec = importlib.util.spec_from_file_location("public_watchdog_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_startup_grace_prevents_premature_restart(control):
    policy = control.TunnelWatchdog()
    policy.started(100)
    assert policy.failure_reason(130, connected=False, alive=True) is None
    assert policy.failure_reason(144.9, connected=False, alive=True) is None
    assert policy.failure_reason(145, connected=False, alive=True) == "no_ready_connections"


def test_short_disconnect_is_tolerated_but_persistent_zero_restarts(control):
    policy = control.TunnelWatchdog()
    policy.started(0)
    policy.failure_reason(50, connected=True, alive=True)
    assert policy.failure_reason(60, connected=False, alive=True) is None
    assert policy.failure_reason(89.9, connected=False, alive=True) is None
    assert policy.failure_reason(90, connected=False, alive=True) == "no_ready_connections"


def test_recovered_connection_resets_the_disconnected_window(control):
    policy = control.TunnelWatchdog()
    policy.started(0)
    policy.failure_reason(50, connected=False, alive=True)
    policy.failure_reason(60, connected=True, alive=True)
    assert policy.disconnected_since is None
    assert policy.failure_reason(100, connected=False, alive=True) is None
    assert policy.failure_reason(129, connected=False, alive=True) is None
    assert policy.failure_reason(130, connected=False, alive=True) == "no_ready_connections"


def test_retry_backoff_is_bounded_and_reset_by_health(control):
    policy = control.TunnelWatchdog()
    policy.started(0)
    policy.failed(45, "no_ready_connections")
    assert not policy.can_start(74.9)
    assert policy.can_start(75)
    policy.started(75)
    policy.failed(120, "no_ready_connections")
    assert policy.retry_at == 180
    for failed_at in (300, 500, 700, 900):
        policy.failed(failed_at, "process_exited")
        assert policy.retry_at == failed_at + 60
    policy.started(960)
    policy.failure_reason(965, connected=True, alive=True)
    assert policy.consecutive_failures == 0
    policy.failed(1000, "process_exited")
    assert policy.retry_at == 1030


def test_process_exit_is_detected_without_waiting_for_startup_grace(control):
    policy = control.TunnelWatchdog()
    policy.started(50)
    assert policy.failure_reason(51, connected=False, alive=False) == "process_exited"


@pytest.mark.parametrize("status,body,expected", [
    (200, '{"readyConnections": 2}', True),
    (200, '{"readyConnections": 0}', False),
    (200, '{}', False),
    (503, '{"readyConnections": 0}', False),
    (200, 'invalid json', False),
])
def test_edge_health_requires_effective_connections(control, monkeypatch, status, body, expected):
    response = io.BytesIO(body.encode())
    response.status = status
    monkeypatch.setattr(control, "build_opener", lambda *a: SimpleNamespace(open=lambda *a, **kw: response))
    assert control.edge_ready() is expected


@pytest.mark.parametrize("failure", ["disconnected", "process_exited"])
@pytest.mark.parametrize("cleanup_failure", [None, "app", "tunnel"])
def test_run_retries_only_tunnel_and_preserves_healthy_app_after_many_failures(
        control, tmp_path, monkeypatch, failure, cleanup_failure):
    runtime = tmp_path / ".public-run"
    release = runtime / "releases" / "synthetic-release"
    (release / "src").mkdir(parents=True)
    (release / "src/main.py").write_text("# synthetic\n", encoding="utf-8")
    config = runtime / "cloudflared-config.yml"
    config.write_text("tunnel: synthetic\n", encoding="utf-8")
    for name, value in {
        "RUNTIME": runtime, "PREPARED": runtime / "release.json",
        "STATE": runtime / "state.json", "STOP": runtime / "stop.json",
        "TUNNEL_CONFIG": config, "PYTHON": tmp_path / "python.exe",
        "CLOUDFLARED": tmp_path / "cloudflared.exe",
    }.items():
        monkeypatch.setattr(control, name, value)
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(control, "time", SimpleNamespace(
        monotonic=lambda: clock.now,
        sleep=lambda seconds: setattr(clock, "now", clock.now + seconds)))
    snapshots, starts, stops = [], [], []

    def read(path):
        if path == control.PREPARED:
            return {"release": str(release)}
        if path == runtime / "network.json":
            return {"mode": "named", "tunnel_uuid": "synthetic", "hostname": "example.invalid"}
        if path == control.STOP:
            if clock.now < 500:
                return {}
            # Inject cleanup failures only when both owned children exist;
            # an empty cooldown interval has no tunnel process to stop.
            if cleanup_failure and not any(
                    child.kind == "tunnel" and child.poll() is None for _, child in starts):
                return {}
            return {"run_id": "test-run"}
        return {}

    class FakeProcess:
        def __init__(self, pid, kind):
            self.pid, self.kind, self.stopped = pid, kind, False

        def poll(self):
            failed = self.kind == "tunnel" and failure == "process_exited" and clock.now < 500
            return 1 if self.stopped or failed else None

    def spawn(command, log_path, **kwargs):
        kind = "app" if command[0] == str(control.PYTHON) else "tunnel"
        child = FakeProcess(len(starts) + 1, kind)
        starts.append((clock.now, child))
        log_path.write_text("", encoding="utf-8")
        return child

    def stop(child):
        if child is not None:
            stops.append((clock.now, child.kind))
            if clock.now >= 500 and child.kind == cleanup_failure:
                raise RuntimeError("injected cleanup failure")
            child.stopped = True

    monkeypatch.setattr(control, "read_json", read)
    monkeypatch.setattr(control, "write_json", lambda path, value: snapshots.append(json.loads(json.dumps(value))))
    monkeypatch.setattr(control, "spawn", spawn)
    monkeypatch.setattr(control, "stop_child", stop)
    monkeypatch.setattr(control, "port_open", lambda: False)
    monkeypatch.setattr(control, "ready", lambda: True)
    monkeypatch.setattr(control, "edge_ready", lambda: False)
    monkeypatch.setattr(control, "child_environment", lambda: {})
    monkeypatch.setattr(control, "process_identity", lambda pid: {"pid": pid})
    control.run("test-run")

    app_starts = [now for now, child in starts if child.kind == "app"]
    tunnel_starts = [now for now, child in starts if child.kind == "tunnel"]
    assert len(app_starts) == 1
    assert len(tunnel_starts) > 4
    assert all(second - first >= 30 for first, second in zip(tunnel_starts, tunnel_starts[1:]))
    assert [(now, kind) for now, kind in stops if kind == "app"] == [(clock.now, "app")]
    assert clock.now >= 500  # The app was stopped only by the explicit synthetic STOP request.
    assert max(state.get("restarts", {}).get("tunnel", 0) for state in snapshots) > 3
    assert all(state.get("status") not in ("failed", "running") for state in snapshots[:-1])
    assert all(state.get("public_url") is None for state in snapshots)
    if cleanup_failure:
        assert snapshots[-1]["status"] == "failed"
        assert "injected cleanup failure" in snapshots[-1]["cleanup_errors"][0]
        assert {kind for now, kind in stops if now >= 500} == {"app", "tunnel"}
    else:
        assert snapshots[-1]["status"] == "stopped"
