"""Lease/watchdog migration tests use fake handles and isolated temporary files."""
import importlib.util
from contextlib import contextmanager
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pytest


def identity(pid, exe="c:/isolated/python.exe"):
    return {"pid": pid, "created": str(pid * 100), "exe": exe}


@pytest.fixture
def live(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "scripts/migrate_live_account.py"
    spec = importlib.util.spec_from_file_location("live_migration_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "MIGRATIONS", tmp_path / ".public-run/migrations")
    module.MIGRATIONS.mkdir(parents=True)
    public = module.public
    for name, path in {"STATE": tmp_path / ".public-run/state.json", "STOP": tmp_path / ".public-run/stop.json",
                       "PROD_DATA": tmp_path / "data-prod", "PROD_ENV": tmp_path / ".env.prod"}.items():
        monkeypatch.setattr(public, name, path)
    record = {"run_id": "test-owned-run", "status": "running", "public_url": "https://same.trycloudflare.com",
              "supervisor": identity(100), "server": identity(101), "tunnel": identity(102, "cloudflared.exe"),
              "restarts": {"server": 0}, "data_dir": str(public.PROD_DATA), "port": public.PORT}
    public.write_json(public.STATE, record)
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt", getpid=lambda: 600))
    monkeypatch.setattr(public, "process_identity", lambda pid: identity(pid))
    monkeypatch.setattr(public, "identity_matches", lambda value: True)
    monkeypatch.setattr(public, "ready", lambda: True)
    monkeypatch.setattr(public, "port_open", lambda: False)
    events = []
    ticks = count()
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: next(ticks) / 10, sleep=lambda _: None))

    @contextmanager
    def mutex(_):
        yield

    monkeypatch.setattr(module, "lease_mutex", mutex)

    class Guard:
        def __init__(self, value, *, access):
            self.identity = value
            self.handle = value["pid"] + 1000
            self.live = True
            events.append(("guard", value["pid"], access))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            events.append(("close", self.identity["pid"]))

        def alive(self):
            return self.live

        def stop(self):
            events.append(("stop-owner", self.identity["pid"]))
            self.live = False

    monkeypatch.setattr(module, "ProcessGuard", Guard)

    def suspend(handle):
        events.append(("suspend", handle))
        return 0

    def resume(handle):
        events.append(("resume", handle))
        public.write_json(public.STATE, {**record, "server": identity(201)})
        return 0

    monkeypatch.setattr(module, "ntdll", lambda: SimpleNamespace(NtSuspendProcess=suspend, NtResumeProcess=resume))

    def spawn(command, log_path, **kwargs):
        events.append(("watchdog-start", command))
        path = Path(command[command.index("--watchdog") + 1])
        lease = public.read_json(path)
        lease.update(phase="armed", watchdog=identity(700))
        public.write_json(path, lease)
        return SimpleNamespace(poll=lambda: None)

    monkeypatch.setattr(public, "spawn", spawn)
    monkeypatch.setattr(public, "stop_owned_app", lambda value: events.append(("stop-app", value["pid"])))

    def migrate(source, target, username, **kwargs):
        events.append(("migrate", kwargs["apply"], username))
        return {"status": "complete", "mode": "apply" if kwargs["apply"] else "preview"}

    monkeypatch.setattr(module, "migrate_account", migrate)
    return SimpleNamespace(module=module, public=public, record=record, events=events, Guard=Guard)


def test_preview_never_starts_watchdog_pauses_or_stops(live):
    result = live.module.migrate_live()
    assert result["mode"] == "preview"
    assert live.events == [("migrate", False, "rdkzqd")]
    assert list(live.module.MIGRATIONS.iterdir()) == []


def test_apply_arms_watchdog_before_pause_and_stops_app_before_migration(live):
    result = live.module.migrate_live(apply=True)
    names = [event[0] for event in live.events]
    assert names.index("migrate") < names.index("watchdog-start") < names.index("suspend") < names.index("stop-app")
    assert live.events[names.index("stop-app") + 1] == ("migrate", True, "rdkzqd")
    assert ("resume", 1100) in live.events
    assert result["public_url"] == live.record["public_url"]
    assert result["tunnel_preserved"] is True
    assert result["supervisor_preserved"] is True
    assert live.public.read_json(Path(result["maintenance_lease"]))["phase"] == "resumed"


def test_preflight_error_never_opens_guard_or_stops_app(live, monkeypatch):
    monkeypatch.setattr(live.module, "migrate_account", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("preflight refusal")))
    with pytest.raises(RuntimeError, match="preflight refusal"):
        live.module.migrate_live(apply=True)
    assert live.events == []


def test_apply_error_resumes_original_supervisor_and_waits_for_ready(live, monkeypatch):
    original = live.module.migrate_account

    def fail(*args, **kwargs):
        if kwargs["apply"]:
            raise RuntimeError("synthetic apply failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(live.module, "migrate_account", fail)
    with pytest.raises(RuntimeError, match="synthetic apply failure"):
        live.module.migrate_live(apply=True)
    assert ("resume", 1100) in live.events
    assert live.public.read_json(live.public.STATE)["server"] == identity(201)


def test_partial_app_stop_failure_still_waits_for_recovery(live, monkeypatch):
    monkeypatch.setattr(live.public, "stop_owned_app", lambda value: (_ for _ in ()).throw(RuntimeError("partial stop")))
    monkeypatch.setattr(live.public, "identity_matches", lambda value: value != live.record["server"])
    with pytest.raises(RuntimeError, match="partial stop"):
        live.module.migrate_live(apply=True)
    assert ("resume", 1100) in live.events
    assert not any(event == ("migrate", True, "rdkzqd") for event in live.events)


def test_watchdog_must_arm_before_any_pause(live, monkeypatch):
    monkeypatch.setattr(live.module, "wait_watchdog", lambda *a: (_ for _ in ()).throw(RuntimeError("watchdog did not arm")))
    with pytest.raises(RuntimeError, match="did not arm"):
        live.module.migrate_live(apply=True)
    assert not any(event[0] in ("suspend", "stop-app", "resume") for event in live.events)
    lease = live.public.read_json(next(live.module.MIGRATIONS.glob("live-*.json")))
    assert lease["phase"] == "cancelled"


def test_pause_failure_restores_guarded_supervisor_without_apply(live, monkeypatch):
    monkeypatch.setattr(live.module, "ntdll", lambda: SimpleNamespace(
        NtSuspendProcess=lambda _: -1, NtResumeProcess=lambda h: live.events.append(("resume", h)) or 0))
    with pytest.raises(RuntimeError, match="could not be paused"):
        live.module.migrate_live(apply=True)
    assert ("resume", 1100) in live.events
    assert not any(event == ("migrate", True, "rdkzqd") for event in live.events)


def test_occupied_port_after_stop_refuses_apply_and_restores(live, monkeypatch):
    monkeypatch.setattr(live.public, "port_open", lambda: True)
    with pytest.raises(RuntimeError, match="remains occupied"):
        live.module.migrate_live(apply=True)
    assert ("resume", 1100) in live.events
    assert not any(event == ("migrate", True, "rdkzqd") for event in live.events)


def lease(live, phase="arming"):
    path = live.module.MIGRATIONS / "live-testlease.json"
    live.public.write_json(path, {"lease_id": "testlease", "phase": phase,
                                 "supervisor": live.record["supervisor"], "owner": identity(600)})
    return path


def test_restore_is_once_and_uses_original_supervisor_handle(live):
    path = lease(live, "paused")
    guard = live.Guard(live.record["supervisor"], access=live.module.SUSPEND_RESUME)
    assert live.module.restore_once(path, guard, "wrapper") is True
    assert live.module.restore_once(path, guard, "watchdog") is False
    assert [e for e in live.events if e[0] == "resume"] == [("resume", 1100)]


def test_timeout_watchdog_stops_wrapper_before_resuming_supervisor(live):
    result = live.module.watchdog(lease(live), timeout=0.2)
    assert result["status"] == "supervisor_recovered_after_timeout"
    names = [e[0] for e in live.events]
    assert names.index("stop-owner") < names.index("resume")
    assert ("stop-owner", 600) in live.events
    assert ("resume", 1100) in live.events
    assert not any(event[0] == "stop-app" for event in live.events)


def test_wrapper_exit_watchdog_recovers_original_supervisor(live, monkeypatch):
    class ExitedOwner(live.Guard):
        def alive(self):
            return self.identity["pid"] != 600

    monkeypatch.setattr(live.module, "ProcessGuard", ExitedOwner)
    result = live.module.watchdog(lease(live), timeout=30)
    assert result["status"] == "supervisor_recovered"
    assert ("resume", 1100) in live.events
    assert not any(event[0] == "stop-owner" for event in live.events)


def test_watchdog_does_not_resume_when_owner_stop_is_not_confirmed(live, monkeypatch):
    class UnstoppableOwner(live.Guard):
        def stop(self):
            raise RuntimeError("owner still alive")

    monkeypatch.setattr(live.module, "ProcessGuard", UnstoppableOwner)
    with pytest.raises(RuntimeError, match="still alive"):
        live.module.watchdog(lease(live), timeout=0.2)
    assert not any(event[0] == "resume" for event in live.events)


def test_normal_completion_does_not_resume_twice_in_watchdog(live, monkeypatch):
    path = lease(live)
    original = live.module.load_lease
    reads = 0

    def completed(path):
        nonlocal reads
        reads += 1
        record = original(path)
        if reads >= 3:
            record["phase"] = "resumed"
        return record

    monkeypatch.setattr(live.module, "load_lease", completed)
    assert live.module.watchdog(path, timeout=30)["status"] == "watchdog_finished"
    assert not any(event[0] == "resume" for event in live.events)


def test_watchdog_diagnostic_failure_stops_owner_before_emergency_resume(live, monkeypatch):
    path = lease(live)
    original = live.module.load_lease
    reads = 0

    def broken_reader(path):
        nonlocal reads
        reads += 1
        if reads >= 3:
            raise RuntimeError("synthetic lease reader failure")
        return original(path)

    monkeypatch.setattr(live.module, "load_lease", broken_reader)
    with pytest.raises(RuntimeError, match="reader failure"):
        live.module.watchdog(path, timeout=30)
    names = [event[0] for event in live.events]
    assert names.index("stop-owner") < names.index("resume")
    assert live.public.read_json(path)["restored_by"] == "watchdog_error"


def test_guard_checks_identity_through_the_same_open_handle(live, monkeypatch):
    real_spec = importlib.util.spec_from_file_location("guard_only_test", Path(__file__).resolve().parents[1] / "scripts/migrate_live_account.py")
    module = importlib.util.module_from_spec(real_spec)
    real_spec.loader.exec_module(module)
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt"))
    calls = []
    kernel = SimpleNamespace(OpenProcess=lambda *args: calls.append(("open", args)) or 987,
                             CloseHandle=lambda handle: calls.append(("close", handle)),
                             WaitForSingleObject=lambda *args: 0x102)
    monkeypatch.setattr(module.public, "_windows_kernel", lambda: kernel)
    monkeypatch.setattr(module.public, "_windows_handle_identity", lambda k, h, p: calls.append(("query", h, p)) or identity(p))
    with module.ProcessGuard(identity(600), access=module.TERMINATE) as guard:
        assert guard.handle == 987
    assert calls[1] == ("query", 987, 600)
    assert calls[-1] == ("close", 987)


def test_changed_process_identity_guard_refuses_and_closes_handle(live, monkeypatch):
    spec = importlib.util.spec_from_file_location("guard_changed_test", Path(__file__).resolve().parents[1] / "scripts/migrate_live_account.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "os", SimpleNamespace(name="nt"))
    closed = []
    kernel = SimpleNamespace(OpenProcess=lambda *args: 987, CloseHandle=closed.append)
    monkeypatch.setattr(module.public, "_windows_kernel", lambda: kernel)
    monkeypatch.setattr(module.public, "_windows_handle_identity", lambda *args: identity(999))
    with pytest.raises(RuntimeError, match="identity changed"):
        module.ProcessGuard(identity(600), access=module.TERMINATE)
    assert closed == [987]


def test_lease_outside_runtime_is_rejected(live):
    with pytest.raises(RuntimeError, match="inside this runtime"):
        live.module.lease_path(live.module.ROOT / "unrelated.json")
