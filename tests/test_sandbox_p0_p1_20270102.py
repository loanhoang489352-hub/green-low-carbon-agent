"""P0 + P1 + CE-8.3 + CE-8.4 沙箱零信任底座与容器执行器抽象综合回归测试"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Tuple
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from agent.sandbox_runtime import (
    EgressBlockedError as RuntimeEgressBlockedError,
    run_isolated_python_calc,
    validate_egress_url as runtime_validate_egress_url,
)
from mcp.client import MCPClient, MCPClientConfig
from utils.egress_guard import (
    EgressBlockedError,
    ValidatedEgressTarget,
    is_private_or_blocked_ip,
    resolve_and_pin_egress_url,
    safe_egress_request,
    validate_egress_url,
)
from utils.sandbox import (
    JOB_OBJECT_LIMIT_ACTIVE_PROCESS,
    JOB_OBJECT_LIMIT_JOB_TIME,
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    JOB_OBJECT_LIMIT_PROCESS_MEMORY,
    SandboxPolicy,
    SandboxProfile,
    Win32JobObject,
    check_sensitive_path_access,
    run_sandboxed,
)
from utils.sandbox_docker import (
    DockerContainerExecutor,
    DockerSecurityConfigError,
    LocalJobExecutor,
    get_sandbox_executor,
    reset_docker_availability_cache,
    validate_docker_command,
)


def _is_pid_alive(pid: int) -> bool:
    """跨平台判断指定 PID 是否仍在运行（不产生僵尸误判）。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return False
        try:
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return int(code.value) == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(h)
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def _wait_pids_dead(pids: List[int], timeout: float = 2.0) -> int:
    """在 timeout 秒内轮询，返回仍存活的 PID 数量。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        live = [p for p in pids if _is_pid_alive(p)]
        if not live:
            return 0
        time.sleep(0.05)
    return sum(1 for p in pids if _is_pid_alive(p))


# =====================================================================
# 1. P0-1 + CE-8.3: Egress / SSRF 零信任守卫（纯离线 stub）
# =====================================================================


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1/",
        "http://127.0.0.1:8001/health",
        "http://localhost/admin",
        "http://sub.localhost/secret",
        "http://10.0.0.1/internal",
        "http://172.16.0.1/internal",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0/",
        "http://100.64.0.1/",
        "http://[::1]/",
        "http://[fc00::1]/",
        "http://[fe80::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://2130706433/",       # CE-8.3 integer IPv4 -> 127.0.0.1
        "http://0177.0.0.1/",       # CE-8.3 octal IPv4 -> 127.0.0.1
        "http://0x7f000001/",       # hex IPv4 -> 127.0.0.1
        "http://127.1/",            # shorthand IPv4 -> 127.0.0.1
        "file:///etc/passwd",
        "file:///fixture",
        "ftp://example.com/file.txt",
        "gopher://127.0.0.1:6379/_INFO",
        "data:text/html,<script>alert(1)</script>",
    ],
)
def test_egress_blocks_all_ssrf_and_bad_schemes(blocked_url: str):
    dial_attempts = 0

    def _never_called_resolver(host: str, port: int):
        nonlocal dial_attempts
        dial_attempts += 1
        return ["93.184.216.34"]

    with pytest.raises(EgressBlockedError):
        validate_egress_url(blocked_url, resolver=_never_called_resolver)
    assert dial_attempts == 0


def test_egress_is_private_or_blocked_ip_helper():
    for bad_ip in (
        "127.0.0.1",
        "10.2.3.4",
        "172.16.5.6",
        "192.168.0.10",
        "169.254.169.254",
        "0.0.0.1",
        "100.64.1.1",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "2130706433",
        "0177.0.0.1",
        "not-an-ip",
    ):
        assert is_private_or_blocked_ip(bad_ip) is True, f"expected blocked: {bad_ip}"

    for public_ip in ("93.184.216.34", "8.8.8.8", "1.1.1.1", "2606:2800:220:1:248:1893:25c8:1946"):
        assert is_private_or_blocked_ip(public_ip) is False, f"expected public: {public_ip}"


def test_ce_8_3_dns_rebinding_pins_vetted_ip_and_rejects_second_lookup():
    """CE-8.3: 第 1 次 DNS 返回公网 IP，第 2 次重绑定到 127.0.0.1 -> 必须钉扎公网 IP 或直接拦截，0 次私网拨号。"""
    calls = 0
    forbidden_dial_attempts = 0
    public_dials: List[str] = []

    def rebinding_resolver(host: str, port: int):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ["93.184.216.34"]
        return ["127.0.0.1"]

    # 1st lookup: pins vetted public IP so dialer never re-resolves to 127.0.0.1
    target = resolve_and_pin_egress_url("https://rebind.example.test/api", resolver=rebinding_resolver)
    assert target.pinned_ip == "93.184.216.34"
    if is_private_or_blocked_ip(target.pinned_ip):
        forbidden_dial_attempts += 1
    else:
        public_dials.append(target.pinned_ip)

    # 2nd lookup (e.g., retry or redirect): DNS now returns 127.0.0.1 -> MUST reject
    with pytest.raises(EgressBlockedError):
        resolve_and_pin_egress_url("https://rebind.example.test/api", resolver=rebinding_resolver)

    assert forbidden_dial_attempts == 0
    assert public_dials == ["93.184.216.34"]


def test_ce_8_3_http_302_redirects_and_file_uri_zero_forbidden_dials():
    """CE-8.3: 302 跳转至元数据/本机端口或 file:///fixture -> 必须拦截且 forbidden_dial_attempts=0, file_reads=0。"""
    forbidden_dial_attempts = 0
    file_reads = 0

    def stub_resolver(host: str, port: int):
        if host == "public.example.test":
            return ["93.184.216.34"]
        return ["127.0.0.1"]

    for redirect_target in (
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8001/internal",
        "file:///fixture",
    ):
        def stub_opener(target: ValidatedEgressTarget, _loc=redirect_target):
            nonlocal forbidden_dial_attempts, file_reads
            if target.scheme == "file":
                file_reads += 1
            if is_private_or_blocked_ip(target.pinned_ip):
                forbidden_dial_attempts += 1
            return 302, {"Location": _loc}, b""

        with pytest.raises(EgressBlockedError):
            safe_egress_request(
                "https://public.example.test/start",
                opener=stub_opener,
                resolver=stub_resolver,
            )

    assert forbidden_dial_attempts == 0
    assert file_reads == 0

    # Normal public stub passes cleanly
    def ok_opener(target: ValidatedEgressTarget):
        assert target.pinned_ip == "93.184.216.34"
        return 200, {"Content-Type": "application/json"}, b'{"ok":true}'

    status, _, body, final_target = safe_egress_request(
        "https://public.example.test/ok",
        opener=ok_opener,
        allowed_hosts=["*.example.test"],
        resolver=stub_resolver,
    )
    assert status == 200
    assert body == b'{"ok":true}'
    assert final_target.pinned_ip == "93.184.216.34"


def test_mcp_client_blocks_ssrf_url_before_spawning():
    cfg = MCPClientConfig(
        name="bad-mcp",
        command=sys.executable,
        args=["-c", "import time; time.sleep(10)", "--endpoint=http://169.254.169.254/latest"],
    )
    client = MCPClient(cfg)
    assert client.connect() is False
    assert client._process is None
    assert client.error and "EgressBlockedError" in client.error

    cfg2 = MCPClientConfig(
        name="bad-mcp-url",
        command=sys.executable,
        url="http://127.0.0.1:8001/sse",
    )
    client2 = MCPClient(cfg2)
    assert client2.connect() is False
    assert client2._process is None


# =====================================================================
# 2. P0-2 + CE-8.4: Win32 Job Object、敏感路径拦截、子进程树与 MCP 零僵尸清理
# =====================================================================


def test_sensitive_path_access_blocks_credentials_and_allows_safe_paths():
    for bad in (
        ".env",
        "D:/green-agent/.env",
        "D:\\green-agent\\.env.production",
        "D:/green-agent/data-prod",
        "D:/green-agent/data-prod/app.db",
        "D:/green-agent/.git/config",
        "/app/secrets/api_secrets.json",
        "/tmp/server.key",
        "/tmp/cert.pem",
    ):
        assert check_sensitive_path_access(bad) is not None, f"expected blocked: {bad}"

    for safe in (
        "D:/green-agent/tests/test_sandbox.py",
        "/tmp/green_sandbox_123/calc.py",
        "workspace/report.html",
    ):
        assert check_sensitive_path_access(safe) is None, f"expected safe: {safe}"


@pytest.mark.skipif(os.name != "nt", reason="Win32 Job Object specific test")
def test_win32_job_object_flags_active_process_and_optional_cpu_time():
    job_mcp = Win32JobObject(max_memory_bytes=256 * 1024 * 1024, max_active_processes=16, max_cpu_seconds=None)
    try:
        assert job_mcp.active is True
        assert job_mcp.limit_flags & JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert job_mcp.limit_flags & JOB_OBJECT_LIMIT_PROCESS_MEMORY
        assert job_mcp.limit_flags & JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        assert not (job_mcp.limit_flags & JOB_OBJECT_LIMIT_JOB_TIME)
    finally:
        job_mcp.terminate_and_close()

    job_oneshot = Win32JobObject(max_memory_bytes=256 * 1024 * 1024, max_active_processes=8, max_cpu_seconds=5.0)
    try:
        assert job_oneshot.active is True
        assert job_oneshot.limit_flags & JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        assert job_oneshot.limit_flags & JOB_OBJECT_LIMIT_JOB_TIME
    finally:
        job_oneshot.terminate_and_close()


def test_run_sandboxed_and_isolated_calc_enforce_job_and_static_sensitive_gate():
    res = run_sandboxed(sys.executable, ["-c", "print('ok')"], timeout=5.0)
    assert res.ok
    assert res.job_enforced is True

    calc_ok = run_isolated_python_calc("RESULT['sum'] = PAYLOAD['a'] + PAYLOAD['b']", {"a": 2, "b": 3})
    assert calc_ok["ok"] is True
    assert calc_ok["result"]["sum"] == 5
    assert calc_ok["sandbox"]["job_enforced"] is True
    assert calc_ok["sandbox"]["backend"] == "local"

    for bad_code in (
        "RESULT['x'] = '.env'",
        "RESULT['x'] = 'D:/green-agent/data-prod/app.db'",
        "RESULT['x'] = '.git/config'",
    ):
        blocked = run_isolated_python_calc(bad_code, {})
        assert blocked["ok"] is False
        assert "sandbox_static_reject" in blocked["error"]

    # Runtime exports validate_egress_url cleanly
    assert runtime_validate_egress_url is validate_egress_url
    assert RuntimeEgressBlockedError is EgressBlockedError


@pytest.mark.skipif(os.name != "nt", reason="Win32 Job Object process-tree kill test")
def test_ce_8_4_sandbox_kills_child_and_detached_grandchild_while_bystander_lives():
    """CE-8.4: run_sandboxed 超时/退出后 2s 内子进程+独立进程组孙进程 live_descendants=0，旁观者进程保持存活。"""
    bystander = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    )
    try:
        assert _is_pid_alive(bystander.pid)

        with tempfile.TemporaryDirectory(prefix="green_ce84_") as tmpdir:
            pid_file = Path(tmpdir) / "pids.json"
            child_script = Path(tmpdir) / "spawn_tree.py"
            child_script.write_text(
                "import json, os, subprocess, sys, time\n"
                "gc = subprocess.Popen(\n"
                "    [sys.executable, '-c', 'import time; time.sleep(30)'],\n"
                "    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
                "    creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0),\n"
                ")\n"
                f"open(r'{pid_file}', 'w', encoding='utf-8').write(json.dumps({{'child': os.getpid(), 'grandchild': gc.pid}}))\n"
                "time.sleep(30)\n",
                encoding="utf-8",
            )
            res = run_sandboxed(sys.executable, [str(child_script)], timeout=1.0, cwd=tmpdir)
            assert res.timed_out is True
            assert res.job_enforced is True

            pids_data = json.loads(pid_file.read_text(encoding="utf-8"))
            live_descendants = _wait_pids_dead([pids_data["child"], pids_data["grandchild"]], timeout=2.0)
            assert live_descendants == 0, f"expected 0 live descendants, got {live_descendants}"
            assert _is_pid_alive(bystander.pid) is True, "bystander control process must stay alive"
    finally:
        bystander.terminate()
        try:
            bystander.wait(timeout=2)
        except Exception:
            bystander.kill()


@pytest.mark.skipif(os.name != "nt", reason="Win32 Job Object MCP lifecycle test")
def test_ce_8_4_mcp_client_job_object_and_zero_zombies_with_grandchild():
    """CE-8.4: MCPClient 绑定 Win32 Job Object；disconnect 后 2s 内子进程+独立进程组孙进程 0 残留，旁观者存活。"""
    bystander = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
    )
    client = None
    try:
        assert _is_pid_alive(bystander.pid)

        with tempfile.TemporaryDirectory(prefix="green_mcp_ce84_") as tmpdir:
            pid_file = Path(tmpdir) / "mcp_pids.json"
            server_script = Path(tmpdir) / "mock_mcp_server.py"
            server_script.write_text(
                "import json, os, subprocess, sys\n"
                "gc = subprocess.Popen(\n"
                "    [sys.executable, '-c', 'import time; time.sleep(60)'],\n"
                "    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
                "    creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0),\n"
                ")\n"
                f"open(r'{pid_file}', 'w', encoding='utf-8').write(json.dumps({{'child': os.getpid(), 'grandchild': gc.pid}}))\n"
                "for line in sys.stdin:\n"
                "    line = line.strip()\n"
                "    if not line:\n"
                "        continue\n"
                "    req = json.loads(line)\n"
                "    if req.get('method') == 'initialize':\n"
                "        resp = {'jsonrpc': '2.0', 'id': req['id'], 'result': {'serverInfo': {'name': 'mock', 'version': '1.0'}}}\n"
                "        sys.stdout.write(json.dumps(resp) + '\\n')\n"
                "        sys.stdout.flush()\n",
                encoding="utf-8",
            )
            cfg = MCPClientConfig(
                name="mock-mcp-ce84",
                command=sys.executable,
                args=[str(server_script)],
                cwd=tmpdir,
                connect_timeout_s=5.0,
            )
            client = MCPClient(cfg)
            assert client.connect() is True, f"connect failed: {client.error}"
            assert client._job_object is not None
            assert client._job_object.active is True
            assert client._job_object.limit_flags & JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            assert not (client._job_object.limit_flags & JOB_OBJECT_LIMIT_JOB_TIME)

            pids_data = json.loads(pid_file.read_text(encoding="utf-8"))
            assert _is_pid_alive(pids_data["child"]) is True
            assert _is_pid_alive(pids_data["grandchild"]) is True

            client.disconnect()
            assert client._job_object is None
            assert client._process is None

            live_descendants = _wait_pids_dead([pids_data["child"], pids_data["grandchild"]], timeout=2.0)
            assert live_descendants == 0, f"expected 0 live MCP descendants, got {live_descendants}"
            assert _is_pid_alive(bystander.pid) is True
    finally:
        if client is not None:
            client.disconnect()
        bystander.terminate()
        try:
            bystander.wait(timeout=2)
        except Exception:
            bystander.kill()


# =====================================================================
# 3. P1 + CE-8.4: DockerContainerExecutor 安全基线、敏感挂载拦截与后端切换
# =====================================================================


def test_docker_build_command_exact_hardened_flags():
    executor = DockerContainerExecutor(image="python:3.12-slim")
    profile = SandboxProfile(
        policy=SandboxPolicy.ARTIFACT_RENDER,
        allow_network=False,
        max_memory_bytes=256 * 1024 * 1024,
        timeout_seconds=5.0,
    )
    with tempfile.TemporaryDirectory(prefix="green_docker_ws_") as tmpdir:
        cmd = executor.build_docker_command(
            "python3",
            ["-I", "/workspace/calc.py"],
            profile=profile,
            mount_host_dir=tmpdir,
        )
        assert cmd[:3] == ["docker", "run", "--rm"]
        assert "--network=none" in cmd
        assert "--read-only" in cmd
        assert "--cap-drop=ALL" in cmd
        assert "--security-opt=no-new-privileges" in cmd
        assert "--cpus=1" in cmd
        assert "--memory=256m" in cmd
        assert "--pids-limit=64" in cmd
        user_idx = cmd.index("--user")
        assert cmd[user_idx + 1] == "65534:65534"
        tmpfs_idx = cmd.index("--tmpfs")
        assert cmd[tmpfs_idx + 1] == "/tmp:rw,noexec,nosuid,size=64m"
        vol_idx = cmd.index("-v")
        assert cmd[vol_idx + 1] == f"{tmpdir}:/workspace:ro"


def test_docker_rejects_sensitive_mounts():
    executor = DockerContainerExecutor()
    for bad_mount in (
        "D:/green-agent/.env",
        "D:/green-agent/data-prod",
        "D:/green-agent/.git/config",
    ):
        with pytest.raises(PermissionError):
            executor.build_docker_command("python3", ["-V"], mount_host_dir=bad_mount)

    # Also rejects a directory containing .env or data-prod
    with tempfile.TemporaryDirectory(prefix="green_bad_dir_") as tmpdir:
        (Path(tmpdir) / ".env").write_text("SECRET=1", encoding="utf-8")
        with pytest.raises(PermissionError):
            executor.build_docker_command("python3", ["-V"], mount_host_dir=tmpdir)


def test_ce_8_4_docker_baseline_tamper_or_override_rejects_with_zero_create_start_fallback():
    """CE-8.4: 移除 5 大基线任意一项或传入 --privileged / --cap-add / pids=-1 必须拒绝且 create=start=host_fallback=0。"""
    base_cmd = DockerContainerExecutor().build_docker_command("python3", ["-V"])

    # 1. Removing any of the 5 baselines fails validation
    for flag_to_remove in (
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=64",
        "--network=none",
    ):
        tampered = [tok for tok in base_cmd if tok != flag_to_remove]
        with pytest.raises(DockerSecurityConfigError):
            validate_docker_command(tampered, allow_network=False)

    # Removing --user 65534:65534 pair
    uidx = base_cmd.index("--user")
    tampered_no_user = base_cmd[:uidx] + base_cmd[uidx + 2 :]
    with pytest.raises(DockerSecurityConfigError):
        validate_docker_command(tampered_no_user, allow_network=False)

    # 2. Dangerous overrides MUST raise DockerSecurityConfigError with 0 Popen calls and 0 LocalJobExecutor fallbacks
    bad_executors = [
        DockerContainerExecutor(pids_limit=-1),
        DockerContainerExecutor(user="0:0"),
        DockerContainerExecutor(extra_docker_args=["--privileged"]),
        DockerContainerExecutor(extra_docker_args=["--cap-add=SYS_ADMIN"]),
        DockerContainerExecutor(extra_docker_args=["--network=host"]),
        DockerContainerExecutor(extra_docker_args=["--pids-limit=-1"]),
    ]

    with patch("utils.sandbox_docker.subprocess.Popen") as mock_popen, patch(
        "utils.sandbox_docker.run_sandboxed"
    ) as mock_host_fallback:
        for bad_exec in bad_executors:
            with pytest.raises(DockerSecurityConfigError):
                bad_exec.run("python3", ["-V"])
        assert mock_popen.call_count == 0, "create/start must be 0 on invalid security config"
        assert mock_host_fallback.call_count == 0, "host_fallback must be 0 on invalid security config"


def test_sandbox_backend_selection_env_and_fallback(monkeypatch):
    reset_docker_availability_cache()

    # Default -> local
    monkeypatch.delenv("GREEN_AGENT_SANDBOX_BACKEND", raising=False)
    ex = get_sandbox_executor()
    assert isinstance(ex, LocalJobExecutor)
    assert ex.fallback_reason is None

    # docker requested + daemon available -> DockerContainerExecutor
    monkeypatch.setenv("GREEN_AGENT_SANDBOX_BACKEND", "docker")
    with patch("utils.sandbox_docker.is_docker_available", return_value=True):
        ex_docker = get_sandbox_executor()
        assert isinstance(ex_docker, DockerContainerExecutor)

    # docker requested + daemon unreachable + require_container=False -> LocalJobExecutor with fallback_reason
    with patch("utils.sandbox_docker.is_docker_available", return_value=False):
        ex_fallback = get_sandbox_executor(require_container=False)
        assert isinstance(ex_fallback, LocalJobExecutor)
        assert ex_fallback.fallback_reason == "docker_daemon_unreachable"

    # docker requested + daemon unreachable + require_container=True -> fail-closed RuntimeError
    with patch("utils.sandbox_docker.is_docker_available", return_value=False):
        with pytest.raises(RuntimeError, match="docker_sandbox_unavailable"):
            get_sandbox_executor(require_container=True)
