"""Isolated restart tests: fake handles only, no real processes or network."""
import importlib.util
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def control(tmp_path, monkeypatch):
    script = Path(__file__).resolve().parents[1] / "scripts/public_server.py"
    spec = importlib.util.spec_from_file_location("public_restart_test", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "RUNTIME", tmp_path)
    monkeypatch.setattr(module, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(module, "STOP", tmp_path / "stop.json")
    monkeypatch.setattr(module, "spawn", lambda *a, **kw: pytest.fail("must not spawn an additional process"))
    monkeypatch.setattr(module, "start", lambda: pytest.fail("must not call start"))
    monkeypatch.setattr(module, "stop", lambda: pytest.fail("must not stop the public supervisor"))
    return module


def identity(pid=101, created="123", exe="c:\\isolated\\python.exe"):
    return {"pid": pid, "created": created, "exe": exe}


class FakeKernel:
    def __init__(self, *, created=123, exe="C:\\isolated\\python.exe", running=True,
                 open_ok=True, query_ok=True, terminate_ok=True, exited=True):
        self.created = created
        self.exe = exe
        self.running = running
        self.open_ok = open_ok
        self.query_ok = query_ok
        self.terminate_ok = terminate_ok
        self.exited = exited
        self.calls = []

    def OpenProcess(self, access, inherit, pid):
        self.calls.append(("open", access, inherit, pid))
        return 456 if self.open_ok else 0

    def WaitForSingleObject(self, handle, wait):
        self.calls.append(("wait", handle, wait))
        return (0x102 if self.running else 0) if wait == 0 else (0 if self.exited else 0x102)

    def GetProcessTimes(self, handle, created, exited, system, user):
        self.calls.append(("times", handle))
        created._obj.dwHighDateTime = self.created >> 32
        created._obj.dwLowDateTime = self.created & 0xFFFFFFFF
        return self.query_ok

    def QueryFullProcessImageNameW(self, handle, flags, buf, size):
        self.calls.append(("image", handle))
        buf.value = self.exe
        return self.query_ok

    def TerminateProcess(self, handle, exit_code):
        self.calls.append(("terminate", handle, exit_code))
        return self.terminate_ok

    def CloseHandle(self, handle):
        self.calls.append(("close", handle))
        return True


def install_kernel(control, monkeypatch, kernel):
    monkeypatch.setattr(control, "os", SimpleNamespace(name="nt", getpid=lambda: 9999))
    monkeypatch.setattr(control, "_windows_kernel", lambda: kernel)


def test_termination_checks_and_kills_same_single_open_handle(control, monkeypatch):
    kernel = FakeKernel(created=(2 << 32) + 123)
    install_kernel(control, monkeypatch, kernel)
    control.terminate_owned_process(identity(created=str((2 << 32) + 123)))
    assert [call[0] for call in kernel.calls] == ["open", "wait", "times", "image", "terminate", "wait", "close"]
    assert kernel.calls[0] == ("open", 0x0001 | 0x1000 | 0x100000, False, 101)
    assert all(call[1] == 456 for call in kernel.calls[1:])
    assert kernel.calls[-1] == ("close", 456)


@pytest.mark.parametrize("options", [
    {"created": 124}, {"exe": "C:\\unrelated\\python.exe"}, {"running": False},
    {"open_ok": False}, {"query_ok": False},
])
def test_stale_or_unqueryable_process_is_not_terminated(control, monkeypatch, options):
    kernel = FakeKernel(**options)
    install_kernel(control, monkeypatch, kernel)
    with pytest.raises(RuntimeError):
        control.terminate_owned_process(identity())
    assert not any(call[0] == "terminate" for call in kernel.calls)
    if options.get("open_ok") is not False:
        assert kernel.calls[-1] == ("close", 456)


@pytest.mark.parametrize("value", [{}, {"pid": 101}, identity(pid=-1), identity(pid=True), identity(pid=9999)])
def test_incomplete_self_or_invalid_identity_never_opens_process(control, monkeypatch, value):
    kernel = FakeKernel()
    install_kernel(control, monkeypatch, kernel)
    with pytest.raises(RuntimeError, match="unsafe"):
        control.terminate_owned_process(value)
    assert kernel.calls == []


@pytest.mark.parametrize("options,message", [
    ({"terminate_ok": False}, "termination failed"), ({"exited": False}, "still pending"),
])
def test_failed_or_pending_termination_closes_handle(control, monkeypatch, options, message):
    kernel = FakeKernel(**options)
    install_kernel(control, monkeypatch, kernel)
    with pytest.raises(RuntimeError, match=message):
        control.terminate_owned_process(identity())
    assert kernel.calls[-1] == ("close", 456)


@pytest.fixture
def running(control, monkeypatch):
    record = {"run_id": "isolated-run", "status": "running",
              "supervisor": identity(pid=100), "server": identity(pid=101),
              "tunnel": identity(pid=102, exe="c:\\isolated\\cloudflared.exe"),
              "public_url": "https://isolated.trycloudflare.com", "restarts": {"server": 0}}
    control.write_json(control.STATE, record)
    monkeypatch.setattr(control, "identity_matches", lambda value: True)
    monkeypatch.setattr(control, "ready", lambda: True)
    ticks = count()
    monkeypatch.setattr(control, "time", SimpleNamespace(monotonic=lambda: next(ticks) / 10, sleep=lambda _: None))
    return record


def test_restart_only_terminates_server_and_preserves_tunnel_url(control, running, monkeypatch):
    terminated = []
    replacement = identity(pid=201, created="456")

    def terminate(value):
        terminated.append(value)
        control.write_json(control.STATE, {**running, "server": replacement, "status": "starting"})

    monkeypatch.setattr(control, "stop_owned_app", terminate)
    result = control.restart_app(timeout_seconds=1)
    assert terminated == [running["server"]]
    assert result["server"] == replacement
    assert result["supervisor"] == running["supervisor"]
    assert result["tunnel"] == running["tunnel"]
    assert result["public_url"] == running["public_url"]
    assert result["local_ready"] is True
    assert not control.STOP.exists()


@pytest.mark.parametrize("mutation", [
    {"server": {}}, {"server": identity(pid=100)}, {"run_id": ""},
    {"status": "stopped"}, {"public_url": None}, {"restarts": {"server": 3}},
])
def test_invalid_runtime_never_terminates_any_child(control, running, monkeypatch, mutation):
    control.write_json(control.STATE, {**running, **mutation})
    monkeypatch.setattr(control, "stop_owned_app", lambda _: pytest.fail("must not terminate"))
    with pytest.raises(RuntimeError):
        control.restart_app()


def test_pending_stop_never_terminates_app(control, running, monkeypatch):
    control.write_json(control.STOP, {"run_id": running["run_id"]})
    monkeypatch.setattr(control, "stop_owned_app", lambda _: pytest.fail("must not terminate"))
    with pytest.raises(RuntimeError, match="stopping"):
        control.restart_app()


@pytest.mark.parametrize("target", ["supervisor", "tunnel"])
def test_unowned_guardian_or_tunnel_never_terminates_app(control, running, monkeypatch, target):
    monkeypatch.setattr(control, "identity_matches", lambda value: value != running[target])
    monkeypatch.setattr(control, "stop_owned_app", lambda _: pytest.fail("must not terminate"))
    with pytest.raises(RuntimeError, match="identity changed"):
        control.restart_app()


def test_timeout_never_starts_an_additional_app(control, running, monkeypatch):
    terminated = []
    monkeypatch.setattr(control, "stop_owned_app", terminated.append)
    with pytest.raises(RuntimeError, match="timed out"):
        control.restart_app(timeout_seconds=0.5)
    assert terminated == [running["server"]]


def test_replacement_must_be_ready(control, running, monkeypatch):
    monkeypatch.setattr(control, "stop_owned_app", lambda _: control.write_json(
        control.STATE, {**running, "server": identity(pid=201)}))
    monkeypatch.setattr(control, "ready", lambda: False)
    with pytest.raises(RuntimeError, match="timed out"):
        control.restart_app(timeout_seconds=0.5)


@pytest.mark.parametrize("mutation,message", [
    ({"supervisor": identity(pid=300)}, "supervisor"),
    ({"run_id": "another-run"}, "supervisor"),
    ({"tunnel": identity(pid=302)}, "tunnel"),
    ({"public_url": "https://changed.trycloudflare.com"}, "tunnel"),
])
def test_changed_supervisor_or_tunnel_fails_without_another_spawn(control, running, monkeypatch, mutation, message):
    monkeypatch.setattr(control, "stop_owned_app", lambda _: control.write_json(
        control.STATE, {**running, **mutation}))
    with pytest.raises(RuntimeError, match=message):
        control.restart_app(timeout_seconds=1)


def test_changed_state_before_termination_is_rejected(control, running, monkeypatch):
    original_read = control.read_json
    reads = 0

    def changing_read(path):
        nonlocal reads
        result = original_read(path)
        if path == control.STATE:
            reads += 1
            if reads > 1:
                result["server"] = identity(pid=201)
        return result

    monkeypatch.setattr(control, "read_json", changing_read)
    monkeypatch.setattr(control, "stop_owned_app", lambda _: pytest.fail("must not terminate"))
    with pytest.raises(RuntimeError, match="state changed"):
        control.restart_app()


def test_cli_dispatches_restart_without_deploying(control, monkeypatch, capsys):
    monkeypatch.setattr(control.sys, "argv", ["public_server.py", "restart-app", "--ready-timeout", "12"])
    calls = []
    monkeypatch.setattr(control, "restart_app", lambda timeout: calls.append(timeout) or {"status": "app_restarted"})
    assert control.main() == 0
    assert calls == [12]
    assert "app_restarted" in capsys.readouterr().out


@pytest.fixture
def app_tree(control, monkeypatch):
    launcher = identity(pid=101, created="123")
    base = str(Path("C:/isolated/base-python.exe").resolve()).lower()
    backend = identity(pid=201, created="456", exe=base)

    class TreeKernel:
        def __init__(self):
            self.calls = []
            self.live = {101: True, 201: True}
            self.access_by_pid = {}

        def OpenProcess(self, access, inherit, pid):
            self.calls.append(("open", pid))
            self.access_by_pid[pid] = access
            return pid + 1000

        def TerminateProcess(self, handle, code):
            self.calls.append(("terminate", handle))
            self.live[handle - 1000] = False
            return True

        def WaitForSingleObject(self, handle, wait):
            return 0x102 if self.live.get(handle - 1000, False) else 0

        def CloseHandle(self, handle):
            self.calls.append(("close", handle))

    kernel = TreeKernel()
    monkeypatch.setattr(control, "os", SimpleNamespace(name="nt", getpid=lambda: 9999))
    monkeypatch.setattr(control.sys, "_base_executable", base)
    monkeypatch.setattr(control, "_windows_kernel", lambda: kernel)
    checked = []

    def query(_kernel, handle, pid):
        checked.append((handle, pid))
        return launcher if pid == launcher["pid"] else backend

    monkeypatch.setattr(control, "_windows_handle_identity", query)
    monkeypatch.setattr(control, "_windows_process_parents", lambda: {101: 100, 201: 101, 202: 101})
    monkeypatch.setattr(control, "process_identity", lambda pid: backend if pid == 201 else identity(pid=pid, exe="c:/windows/conhost.exe"))
    monkeypatch.setattr(control, "_windows_listener_pids", lambda port: {201})
    pauses = []
    monkeypatch.setattr(control, "_windows_pause_process", lambda handle, *, suspend: pauses.append((handle, suspend)))
    return SimpleNamespace(launcher=launcher, backend=backend, kernel=kernel, checked=checked, pauses=pauses)


def test_app_stop_terminates_only_pinned_backend_and_launcher(control, app_tree):
    control.stop_owned_app(app_tree.launcher)
    assert app_tree.checked == [(1101, 101), (1201, 201)]
    assert [c for c in app_tree.kernel.calls if c[0] == "terminate"] == [("terminate", 1201), ("terminate", 1101)]
    assert app_tree.kernel.calls[-2:] == [("close", 1201), ("close", 1101)]
    assert app_tree.pauses == []


@pytest.mark.parametrize("problem", ["launcher_reused", "older_child", "wrong_exe", "wrong_parent", "unknown_listener", "multiple_backend"])
def test_app_stop_refuses_wrong_owner_without_any_termination(control, app_tree, monkeypatch, problem):
    if problem == "launcher_reused":
        monkeypatch.setattr(control, "_windows_handle_identity", lambda *a: identity(created="999"))
    elif problem in ("older_child", "wrong_exe"):
        changed = {**app_tree.backend, **({"created": "122"} if problem == "older_child" else {"exe": "c:/unrelated/python.exe"})}
        monkeypatch.setattr(control, "_windows_handle_identity", lambda k, h, pid: app_tree.launcher if pid == 101 else changed)
    elif problem == "wrong_parent":
        monkeypatch.setattr(control, "_windows_process_parents", lambda: {201: 999})
    elif problem == "unknown_listener":
        monkeypatch.setattr(control, "_windows_listener_pids", lambda port: {999})
    else:
        monkeypatch.setattr(control, "process_identity", lambda pid: {**app_tree.backend, "pid": pid})
    with pytest.raises(RuntimeError):
        control.stop_owned_app(app_tree.launcher)
    assert not any(call[0] == "terminate" for call in app_tree.kernel.calls)
    assert app_tree.kernel.calls[-1] == ("close", 1101)


def test_unbound_known_app_freezes_launcher_before_stopping_backend(control, app_tree, monkeypatch):
    monkeypatch.setattr(control, "_windows_listener_pids", lambda port: set())
    control.stop_owned_app(app_tree.launcher, require_listener=False)
    assert app_tree.pauses == [(1101, True)]
    assert app_tree.kernel.access_by_pid[101] & 0x0800
    assert [c for c in app_tree.kernel.calls if c[0] == "terminate"] == [("terminate", 1201), ("terminate", 1101)]


def test_bound_app_does_not_request_unneeded_suspend_right(control, app_tree):
    control.stop_owned_app(app_tree.launcher)
    assert not app_tree.kernel.access_by_pid[101] & 0x0800


def test_unbound_failure_resumes_same_launcher_and_closes_handles(control, app_tree, monkeypatch):
    monkeypatch.setattr(control, "_windows_process_parents", lambda: {201: 999})
    with pytest.raises(RuntimeError):
        control.stop_owned_app(app_tree.launcher, require_listener=False)
    assert app_tree.pauses == [(1101, True), (1101, False)]
    assert app_tree.kernel.calls[-1] == ("close", 1101)


def test_stop_child_known_python_uses_safe_backend_stop(control, monkeypatch):
    monkeypatch.setattr(control, "os", SimpleNamespace(name="nt", getpid=lambda: 9999))
    calls = []
    child = SimpleNamespace(pid=101, args=[str(control.PYTHON), "main.py"], poll=lambda: None,
                            terminate=lambda: pytest.fail("must not launcher-only terminate"),
                            wait=lambda timeout: calls.append(("wait", timeout)))
    monkeypatch.setattr(control, "process_identity", lambda pid: identity(pid=pid))
    monkeypatch.setattr(control, "stop_owned_app", lambda value, **kw: calls.append((value, kw)))
    control.stop_child(child)
    assert calls == [(identity(), {"require_listener": False}), ("wait", 8)]


def test_stop_child_tunnel_keeps_own_popen_handling(control, monkeypatch):
    calls = []
    monkeypatch.setattr(control, "stop_owned_app", lambda *a, **kw: pytest.fail("must not call app helper"))
    child = SimpleNamespace(args=["cloudflared.exe"], poll=lambda: None,
                            terminate=lambda: calls.append("terminate"), wait=lambda timeout: calls.append("wait"))
    control.stop_child(child)
    assert calls == ["terminate", "wait"]
