"""Application-exit observations with fake children, clocks and local files only.

LOOP78_CONTROL_PATH selects the frozen baseline or candidate controller.  No
subprocess, socket, credential read or production runtime is used by this suite.
"""
from __future__ import annotations

import importlib.util
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest


EVENT_FIELDS = {
    "event", "run_id", "pid", "launch_attempt", "phase", "reason",
    "observed_at", "exit_code", "exit_code_hex", "stop_requested",
}
PRIVATE_SENTINEL = "synthetic-private-input-MUST-NOT-APPEAR"


@pytest.fixture
def control():
    path = Path(os.environ.get(
        "LOOP78_CONTROL_PATH",
        str(Path(__file__).resolve().parents[1] / "scripts/public_server.py"),
    )).resolve()
    spec = importlib.util.spec_from_file_location("public_exit_observation_loop78", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeChild:
    def __init__(self, harness, pid, kind, plan):
        self.harness, self.pid, self.kind, self.plan = harness, pid, kind, plan
        self.started_at = harness.now
        self.returncode = None
        self.args = [PRIVATE_SENTINEL]

    def poll(self):
        after = self.plan.get("exit_after")
        if (self.returncode is None and after is not None
                and self.harness.now >= self.started_at + after):
            self.returncode = self.plan.get("exit_code", 1)
        return self.returncode


class Harness:
    def __init__(self, control, tmp_path, monkeypatch):
        self.control = control
        self.now = 0.0
        self.stop_at = 8.0
        self.plans = [{}]
        self.children, self.starts, self.stops, self.snapshots, self.lines = [], [], [], [], []
        self.log_errors = False
        self.log_error_count = 0
        self.stop_error = False
        self.port_taken_after_exit = False
        self.run_id = "loop78-synthetic-run"
        runtime = tmp_path / ".public-run"
        release = runtime / "releases" / "synthetic"
        (release / "src").mkdir(parents=True)
        (release / "src/main.py").write_text("# never executed\n", encoding="utf-8")
        for name, value in {
            "RUNTIME": runtime, "ROOT": tmp_path,
            "PREPARED": runtime / "release.json", "STATE": runtime / "state.json",
            "STOP": runtime / "stop.json", "TUNNEL_CONFIG": runtime / "tunnel.yml",
            "PYTHON": tmp_path / "never-start-python.exe",
            "CLOUDFLARED": tmp_path / "never-start-cloudflared.exe",
            "PROD_ENV": tmp_path / "do-not-read.env",
            "PROD_DATA": tmp_path / "do-not-open-databases",
        }.items():
            monkeypatch.setattr(control, name, value)
        control.write_json(control.PREPARED, {"release": str(release)})
        control.TUNNEL_CONFIG.write_text("tunnel: synthetic\n", encoding="utf-8")
        control.write_json(runtime / "network.json", {
            "mode": "named", "tunnel_uuid": "synthetic", "hostname": "synthetic.invalid",
        })
        original_read, original_write = control.read_json, control.write_json

        def read(path):
            if path == control.STOP:
                return {"run_id": self.run_id} if self.now >= self.stop_at else {}
            return original_read(path)

        def write(path, value):
            original_write(path, value)
            if path == control.STATE:
                self.snapshots.append((self.now, json.loads(json.dumps(value))))

        def sleep(seconds):
            self.now += seconds
            assert self.now < 2000, "Synthetic loop failed to terminate"

        def print_line(value, *args, **kwargs):
            text = str(value)
            try:
                event = json.loads(text)
            except (TypeError, ValueError):
                event = None
            if isinstance(event, dict) and event.get("event") == "app_exit_observation":
                assert kwargs.get("flush") is True
                if self.log_errors:
                    self.log_error_count += 1
                    raise OSError("synthetic unavailable supervisor log")
            self.lines.append(text)

        monkeypatch.setattr(control, "read_json", read)
        monkeypatch.setattr(control, "write_json", write)
        monkeypatch.setattr(control, "time", SimpleNamespace(monotonic=lambda: self.now, sleep=sleep))
        monkeypatch.setattr(control, "utc_now", lambda: (
            datetime(2026, 11, 21, tzinfo=timezone.utc) + timedelta(seconds=self.now)
        ).isoformat(timespec="seconds"))
        # Change only the imported module's OS facade, never global os.name.
        monkeypatch.setattr(control, "os", SimpleNamespace(name="nt", getpid=lambda: 9876, fsync=os.fsync))
        monkeypatch.setattr(control, "process_identity", lambda pid: {"pid": pid, "created": "synthetic"})
        monkeypatch.setattr(control, "port_open", self.port_open)
        monkeypatch.setattr(control, "ready", self.ready)
        monkeypatch.setattr(control, "edge_ready", lambda: True)
        monkeypatch.setattr(control, "child_environment", lambda: {"SYNTHETIC_SECRET": PRIVATE_SENTINEL})
        monkeypatch.setattr(control, "spawn", self.spawn)
        monkeypatch.setattr(control, "stop_child", self.stop)
        monkeypatch.setattr(control, "print", print_line, raising=False)
        # These are not part of the tested run path; fail locally if reached.
        monkeypatch.setattr(control, "build_opener", lambda *a, **k: pytest.fail("Network was attempted"))
        monkeypatch.setattr(control, "read_env", lambda *a, **k: pytest.fail("Credential read was attempted"))

    @property
    def apps(self):
        return [child for child in self.children if child.kind == "app"]

    @property
    def events(self):
        parsed = []
        for line in self.lines:
            try:
                value = json.loads(line)
            except ValueError:
                continue
            if isinstance(value, dict) and value.get("event") == "app_exit_observation":
                parsed.append(value)
        return parsed

    @property
    def state(self):
        return json.loads(self.control.STATE.read_text(encoding="utf-8"))

    def port_open(self):
        return bool(self.port_taken_after_exit and self.apps and self.apps[-1].poll() is not None)

    def ready(self):
        if not self.apps:
            return False
        app = self.apps[-1]
        ready_after = app.plan.get("ready_after", 0)
        return (app.poll() is None and ready_after is not None
                and self.now >= app.started_at + ready_after)

    def spawn(self, command, log_path, **kwargs):
        kind = "app" if command[0] == str(self.control.PYTHON) else "tunnel"
        plan = self.plans[min(len(self.apps), len(self.plans) - 1)] if kind == "app" else {}
        child = FakeChild(self, len(self.children) + 101, kind, plan)
        self.children.append(child)
        self.starts.append((self.now, kind, child.pid))
        log_path.write_text("", encoding="utf-8")
        return child

    def stop(self, child):
        if child is None:
            return
        # Retain the exact state visible before any synthetic termination.
        self.stops.append((self.now, child.pid, child.kind, self.state))
        if child.kind == "app" and self.stop_error:
            raise OSError("synthetic stop failed")
        if child.poll() is None:
            child.returncode = 77

    def run(self):
        self.control.run(self.run_id)


@pytest.fixture
def harness(control, tmp_path, monkeypatch):
    return Harness(control, tmp_path, monkeypatch)


def test_healthy_app_explicit_stop_does_not_create_failure(harness):
    harness.run()
    assert harness.state["status"] == "stopped"
    assert len(harness.apps) == 1
    assert harness.apps[0].returncode == 77  # Cleanup's nonzero code is not an app failure.
    assert harness.events == []
    assert harness.state.get("last_app_exit") is None


def test_stop_during_startup_does_not_create_failure(harness):
    harness.plans = [{"ready_after": None}]
    harness.stop_at = 3
    harness.run()
    assert harness.now == 3
    assert harness.state["status"] == "stopped"
    assert len(harness.apps) == 1
    assert harness.events == []
    assert harness.state.get("last_app_exit") is None


@pytest.mark.parametrize("code,hex_code", [
    (0, "0x00000000"), (7, "0x00000007"),
    (-1073741819, "0xC0000005"), (3221225477, "0xC0000005"),
    (-1, "0xFFFFFFFF"), (4294967295, "0xFFFFFFFF"),
])
def test_runtime_exit_preserves_poll_code_and_windows_bits(harness, code, hex_code):
    harness.plans = [{"exit_after": 2, "exit_code": code}, {}]
    harness.run()
    assert len(harness.events) == 1
    event = harness.events[0]
    assert event["exit_code"] == code
    assert event["exit_code_hex"] == hex_code
    assert event["phase"] == "runtime" and event["reason"] == "observed_exit"
    assert event["stop_requested"] is False
    assert event["pid"] == harness.apps[0].pid and event["launch_attempt"] == 1
    assert harness.state["restarts"]["server"] == 1
    assert len(harness.apps) == 2


@pytest.mark.parametrize("code", [-15, 3])
def test_non_windows_return_code_is_not_reinterpreted_as_windows(harness, code):
    harness.control.os.name = "posix"
    harness.plans = [{"exit_after": 2, "exit_code": code}, {}]
    harness.run()
    assert len(harness.events) == 1
    assert harness.events[0]["exit_code"] == code
    assert harness.events[0]["exit_code_hex"] is None


@pytest.mark.parametrize("code", [0, 3221225477])
def test_startup_process_exit_is_observed_not_readiness_timeout(harness, code):
    harness.plans = [{"exit_after": 1, "exit_code": code, "ready_after": None}, {}]
    harness.run()
    assert len(harness.events) == 1
    event = harness.events[0]
    assert event["phase"] == "startup" and event["reason"] == "observed_exit"
    assert event["exit_code"] == code and event["stop_requested"] is False
    assert event["pid"] == harness.apps[0].pid
    assert len(harness.apps) == 2


def test_startup_timeout_recorded_before_stop_and_not_counted_twice(harness):
    harness.plans = [{"ready_after": None}, {}]
    harness.stop_at = 128
    harness.run()
    assert len(harness.events) == 1
    event = harness.events[0]
    assert event["phase"] == "startup" and event["reason"] == "startup_not_ready"
    assert event["exit_code"] is None and event["exit_code_hex"] is None
    assert event["stop_requested"] is True
    first_stop = next(row for row in harness.stops if row[1] == harness.apps[0].pid)
    assert first_stop[0] == 120
    assert first_stop[3]["last_app_exit"] == event
    assert harness.apps[0].returncode == 77
    assert harness.state["last_app_exit"] == event
    assert harness.state["restarts"]["server"] == 1
    assert len(harness.apps) == 2


@pytest.mark.parametrize("plan", [
    {"exit_after": 2, "exit_code": 9},
    {"exit_after": 1, "exit_code": 9, "ready_after": None},
    {"ready_after": None},
], ids=["runtime-exit", "startup-exit", "startup-not-ready"])
def test_fourth_failure_is_saved_without_fifth_launch(harness, plan):
    harness.plans = [plan]
    harness.stop_at = 1000
    harness.run()
    assert len(harness.apps) == 4
    assert len(harness.events) == 4
    assert [event["launch_attempt"] for event in harness.events] == [1, 2, 3, 4]
    assert [event["pid"] for event in harness.events] == [app.pid for app in harness.apps]
    assert harness.state["status"] == "failed"
    # Existing startup-only failures never reach the normal restart-state write.
    # Their unchanged cap is verified by four launches and the terminal error.
    if plan.get("ready_after", 0) is not None:
        assert harness.state["restarts"]["server"] == 4
    assert harness.state["last_app_exit"] == harness.events[-1]
    assert "App failed repeatedly" in harness.state["error"]
    assert all(not isinstance(value, list) for value in harness.state.values())


def test_recovered_app_keeps_last_observation_in_later_running_states(harness):
    harness.plans = [{"exit_after": 2, "exit_code": 8}, {}]
    harness.run()
    assert len(harness.events) == 1
    event = harness.events[0]
    recovered = [state for _, state in harness.snapshots
                 if state.get("status") == "running"
                 and state.get("server", {}).get("pid") == harness.apps[1].pid]
    assert len(recovered) >= 2
    assert all(state["last_app_exit"] == event for state in recovered)
    assert harness.state["last_app_exit"] == event


@pytest.mark.parametrize("plan,stop_at", [
    ({"exit_after": 2, "exit_code": 8}, 8),
    ({"exit_after": 1, "exit_code": 8, "ready_after": None}, 8),
    ({"ready_after": None}, 128),
], ids=["runtime", "startup-exit", "startup-not-ready"])
def test_observation_is_fixed_whitelist_utc_and_contains_no_private_material(harness, plan, stop_at):
    harness.plans = [plan, {}]
    harness.stop_at = stop_at
    harness.run()
    assert len(harness.events) == 1
    event = harness.events[0]
    assert set(event) == EVENT_FIELDS
    assert event["event"] == "app_exit_observation"
    assert event["run_id"] == harness.run_id
    assert type(event["pid"]) is int and type(event["launch_attempt"]) is int
    stamp = datetime.fromisoformat(event["observed_at"].replace("Z", "+00:00"))
    assert stamp.utcoffset() == timedelta(0)
    assert PRIVATE_SENTINEL not in json.dumps(event)
    assert "command" not in event and "environment" not in event and "error" not in event


@pytest.mark.parametrize("plan,stop_at", [
    ({"exit_after": 2, "exit_code": 11}, 8),
    ({"ready_after": None}, 128),
], ids=["runtime-exit", "startup-not-ready"])
def test_log_oserror_does_not_stop_recovery_or_lose_state(harness, plan, stop_at):
    harness.plans = [plan, {}]
    harness.stop_at, harness.log_errors = stop_at, True
    harness.run()
    assert harness.log_error_count == 1
    assert len(harness.apps) == 2
    assert harness.state["status"] == "stopped"
    assert harness.state["restarts"]["server"] == 1
    assert harness.state["last_app_exit"]["pid"] == harness.apps[0].pid
    assert "error" not in harness.state


def test_fourth_failure_survives_log_oserror(harness):
    harness.plans = [{"exit_after": 2, "exit_code": 12}]
    harness.stop_at, harness.log_errors = 1000, True
    harness.run()
    assert harness.log_error_count == 4
    assert len(harness.apps) == 4
    assert harness.state["status"] == "failed"
    assert harness.state["last_app_exit"]["launch_attempt"] == 4
    assert harness.state["last_app_exit"]["exit_code"] == 12
    assert "App failed repeatedly" in harness.state["error"]


def test_exit_is_saved_before_replacement_port_ownership_guard(harness):
    harness.plans = [{"exit_after": 2, "exit_code": 13}]
    harness.port_taken_after_exit = True
    harness.run()
    assert len(harness.apps) == 1
    assert len(harness.events) == 1
    assert harness.state["status"] == "failed"
    assert harness.state["last_app_exit"]["exit_code"] == 13
    assert "unmanaged process acquired 8001" in harness.state["error"]


def test_startup_stop_failure_preserves_pre_stop_observation(harness):
    harness.plans = [{"ready_after": None}]
    harness.stop_at, harness.stop_error = 1000, True
    harness.run()
    assert len(harness.apps) == 1
    assert len(harness.events) == 1
    event = harness.events[0]
    assert event["reason"] == "startup_not_ready" and event["exit_code"] is None
    assert event["stop_requested"] is True
    assert harness.state["last_app_exit"] == event
    assert harness.state["status"] == "failed"
    assert harness.apps[0].poll() is None  # A request is not proof of successful termination.
