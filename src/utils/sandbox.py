"""
子进程沙箱 v2 (Codex 开源架构启发: SandboxPolicy × ApprovalPolicy 解耦 + Win32 Job Object / POSIX rlimit)

隔离执行 —— 用于 MCP stdio 服务、受控 Python 核验与 HTML 报告沙箱:
- 策略解耦: SandboxPolicy (read_only / workspace_write / artifact_render) × ApprovalPolicy (never / on_request / untrusted)
- 环境净化: 子进程默认不继承父环境中的 LLM key / DB 凭据,只透传白名单
- 跨平台资源限制:
  - POSIX: preexec_fn 设置 RLIMIT_AS / RLIMIT_CPU / RLIMIT_NOFILE
  - Windows: Win32 Job Object (CreateJobObjectW + JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE + ProcessMemoryLimit) + CREATE_NO_WINDOW
- 超时强杀(整棵子进程树) + 输出截断(防撑爆内存)

安全边界声明: 本模块提供 OS 进程/作业对象级隔离与配额限制,适用于受控工具、MCP 服务与报告渲染;
若需运行不可信第三方任意二进制,应结合容器/微虚拟机 (Docker/gVisor)。
"""
from __future__ import annotations

import ctypes
from contextvars import ContextVar
from ctypes import wintypes
from dataclasses import dataclass, field, asdict
from enum import Enum
import os
import subprocess
import threading
from typing import Any, Dict, List, Optional

# Scoped to an individual calculation. No global command capture or environment logging.
calc_observer = ContextVar("calc_observer", default=None)


def notify_calc_started():
    observer = calc_observer.get()
    if observer is not None:
        observer.started()


_BASE_ENV_KEYS = (
    "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE",
    "TMPDIR", "TEMP", "TMP",
    "PYTHONPATH", "PYTHONUNBUFFERED", "PYTHONIOENCODING", "PYTHONUTF8",
    "SystemRoot", "WINDIR", "COMSPEC", "PATHEXT",
    "SSL_CERT_FILE", "CURL_CA_BUNDLE",
)

_DEFAULT_MAX_MEMORY_BYTES = 1024 * 1024 * 1024  # 1GB
_DEFAULT_MAX_CPU_SECONDS = 60
_DEFAULT_MAX_OPEN_FILES = 256
_DEFAULT_MAX_ACTIVE_PROCESSES = 16
_DEFAULT_MAX_POSIX_NPROC = 64
_DEFAULT_MAX_FILE_SIZE_BYTES = 64 * 1024 * 1024  # 64 MiB
_DEFAULT_MAX_OUTPUT_BYTES = 1 * 1024 * 1024  # 1MB


_SENSITIVE_FILE_NAMES = frozenset({
    ".env",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "secrets.toml",
    "secrets.ini",
    "credentials.json",
    "token.json",
    "id_rsa",
    "id_ed25519",
    ".npmrc",
    ".pypirc",
})

_SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".env")


def check_sensitive_path_access(path_str: str) -> Optional[str]:
    """检测路径是否指向敏感凭据或生产数据（.env / data-prod / .git/config / secrets）。

    Returns:
        命中时返回拦截原因字符串；安全时返回 None。
    """
    if not path_str:
        return None
    raw = str(path_str).strip().strip("\"'")
    if not raw:
        return None
    norm = raw.replace("\\", "/").lower()
    parts = [p for p in norm.split("/") if p and p != "."]
    if not parts:
        return None

    joined = "/".join(parts)
    if ".git/config" in joined:
        return "sensitive_path:.git/config"
    if ".git/credentials" in joined:
        return "sensitive_path:.git/credentials"
    if ".aws/credentials" in joined:
        return "sensitive_path:.aws/credentials"

    for part in parts:
        if part == "data-prod" or part.startswith("data-prod-"):
            return f"sensitive_path:{part}"
        if part == ".env" or part.startswith(".env.") or part.endswith(".env"):
            return f"sensitive_path:{part}"
        if part in ("secrets", ".secrets"):
            return f"sensitive_path:{part}"
        if part in _SENSITIVE_FILE_NAMES:
            return f"sensitive_path:{part}"

    basename = parts[-1]
    if any(basename.endswith(suf) for suf in _SENSITIVE_SUFFIXES):
        return f"sensitive_path:{basename}"
    if "secret" in basename and basename.endswith((".json", ".yaml", ".yml", ".toml", ".ini", ".txt", ".env")):
        return f"sensitive_path:{basename}"

    return None


class SandboxPolicy(str, Enum):
    READ_ONLY = "read_only"
    WORKSPACE_WRITE = "workspace_write"
    ARTIFACT_RENDER = "artifact_render"


class ApprovalPolicy(str, Enum):
    NEVER = "never"
    ON_REQUEST = "on_request"
    UNTRUSTED = "untrusted"


@dataclass(frozen=True)
class SandboxProfile:
    policy: SandboxPolicy = SandboxPolicy.READ_ONLY
    approval: ApprovalPolicy = ApprovalPolicy.ON_REQUEST
    allow_network: bool = False
    max_memory_bytes: int = 512 * 1024 * 1024  # 512 MiB
    timeout_seconds: float = 10.0
    max_output_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES
    allowed_write_root: Optional[str] = None
    max_active_processes: int = _DEFAULT_MAX_ACTIVE_PROCESSES
    max_cpu_seconds: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["policy"] = self.policy.value
        d["approval"] = self.approval.value
        return d


@dataclass
class SandboxResult:
    """一次性沙箱执行结果"""
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    timed_out: bool = False
    job_enforced: bool = False
    policy: str = "read_only"

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "job_enforced": self.job_enforced,
            "policy": self.policy,
            "stdout_bytes": len(self.stdout.encode("utf-8", errors="ignore")),
            "stderr_bytes": len(self.stderr.encode("utf-8", errors="ignore")),
        }


def sandbox_env(
    extra_keys: Optional[List[str]] = None,
    *,
    extra_vars: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """构造净化后的子进程环境:仅透传基础安全键 + 白名单键。"""
    env: Dict[str, str] = {}
    for k in _BASE_ENV_KEYS:
        if k in os.environ:
            env[k] = os.environ[k]
    for k in (extra_keys or []):
        if k in os.environ:
            env[k] = os.environ[k]
    for k, v in (extra_vars or {}).items():
        if v is not None:
            env[str(k)] = str(v)
    return env


def _posix_preexec(
    max_mem: int = _DEFAULT_MAX_MEMORY_BYTES,
    max_cpu: int = _DEFAULT_MAX_CPU_SECONDS,
    max_nproc: int = _DEFAULT_MAX_POSIX_NPROC,
    max_fsize: int = _DEFAULT_MAX_FILE_SIZE_BYTES,
):
    def _apply():
        try:
            import resource
        except Exception:
            return
        limits = [
            ("RLIMIT_AS", (max_mem, max_mem)),
            ("RLIMIT_CPU", (max_cpu, max_cpu)),
            ("RLIMIT_NOFILE", (_DEFAULT_MAX_OPEN_FILES, _DEFAULT_MAX_OPEN_FILES)),
            ("RLIMIT_NPROC", (max_nproc, max_nproc)),
            ("RLIMIT_FSIZE", (max_fsize, max_fsize)),
        ]
        for attr, val in limits:
            res_id = getattr(resource, attr, None)
            if res_id is None:
                continue
            try:
                resource.setrlimit(res_id, val)
            except Exception:
                pass
    return _apply


# ---------- Windows Win32 Job Object Enforcement ----------

JOB_OBJECT_LIMIT_JOB_TIME = 0x00000004
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000


class _Win32JobObject:
    """Binds a Windows child process into a Win32 Job Object with kill-on-close, memory, process-count & CPU caps."""

    def __init__(
        self,
        *,
        max_memory_bytes: int = 512 * 1024 * 1024,
        max_active_processes: Optional[int] = _DEFAULT_MAX_ACTIVE_PROCESSES,
        max_cpu_seconds: Optional[float] = None,
    ) -> None:
        self.handle = None
        self.active = False
        self.max_memory_bytes = max(64 * 1024 * 1024, int(max_memory_bytes))
        self.max_active_processes = (
            int(max_active_processes) if max_active_processes is not None and int(max_active_processes) > 0 else None
        )
        self.max_cpu_seconds = (
            float(max_cpu_seconds) if max_cpu_seconds is not None and float(max_cpu_seconds) > 0 else None
        )
        self.limit_flags = 0
        if os.name != "nt":
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
            kernel32.CreateJobObjectW.restype = wintypes.HANDLE
            hjob = kernel32.CreateJobObjectW(None, None)
            if not hjob:
                return

            class IO_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("ReadOperationCount", ctypes.c_uint64),
                    ("WriteOperationCount", ctypes.c_uint64),
                    ("OtherOperationCount", ctypes.c_uint64),
                    ("ReadTransferCount", ctypes.c_uint64),
                    ("WriteTransferCount", ctypes.c_uint64),
                    ("OtherTransferCount", ctypes.c_uint64),
                ]

            class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                    ("IoInfo", IO_COUNTERS),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            JobObjectExtendedLimitInformation = 9

            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            flags = (
                JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                | JOB_OBJECT_LIMIT_PROCESS_MEMORY
                | JOB_OBJECT_LIMIT_JOB_MEMORY
            )
            if self.max_active_processes is not None:
                flags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                info.BasicLimitInformation.ActiveProcessLimit = self.max_active_processes
            if self.max_cpu_seconds is not None:
                flags |= JOB_OBJECT_LIMIT_JOB_TIME
                # PerJobUserTimeLimit is expressed in 100-nanosecond ticks
                info.BasicLimitInformation.PerJobUserTimeLimit = max(1, int(self.max_cpu_seconds * 10_000_000))

            info.BasicLimitInformation.LimitFlags = flags
            info.ProcessMemoryLimit = self.max_memory_bytes
            info.JobMemoryLimit = self.max_memory_bytes

            kernel32.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
            ]
            kernel32.SetInformationJobObject.restype = wintypes.BOOL
            ok = kernel32.SetInformationJobObject(
                hjob, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
            )
            if ok:
                self.handle = hjob
                self.active = True
                self.limit_flags = flags
            else:
                kernel32.CloseHandle(hjob)
        except Exception:
            self.handle = None
            self.active = False

    def assign(self, pid: int) -> bool:
        if not self.active or not self.handle or os.name != "nt":
            return False
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            PROCESS_SET_QUOTA = 0x0100
            PROCESS_TERMINATE = 0x0001
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            hproc = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, int(pid))
            if not hproc:
                return False
            try:
                kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
                kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
                return bool(kernel32.AssignProcessToJobObject(self.handle, hproc))
            finally:
                kernel32.CloseHandle(hproc)
        except Exception:
            return False

    def terminate_and_close(self) -> None:
        if not self.handle or os.name != "nt":
            return
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
            kernel32.TerminateJobObject(self.handle, 1)
        except Exception:
            pass
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle(self.handle)
        except Exception:
            pass
        self.handle = None
        self.active = False


Win32JobObject = _Win32JobObject


def sandbox_popen_kwargs(
    env_extra_keys: Optional[List[str]] = None,
    cwd: Optional[str] = None,
    env: Optional[Dict[str, str]] = None,
    *,
    max_memory_bytes: int = _DEFAULT_MAX_MEMORY_BYTES,
) -> Dict[str, Any]:
    """返回传给 subprocess.Popen 的沙箱 kwargs(env + 跨平台隔离)。"""
    kwargs: Dict[str, Any] = {"env": env if env is not None else sandbox_env(env_extra_keys)}
    if cwd:
        kwargs["cwd"] = cwd
    if os.name == "posix":
        kwargs["preexec_fn"] = _posix_preexec(max_memory_bytes, _DEFAULT_MAX_CPU_SECONDS)
    elif os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return kwargs


def _read_bounded_stream(stream: Any, limit_bytes: int, sink: List[bytes]) -> None:
    """Read at most limit_bytes + 1 bytes from stream into sink; drain overflow safely."""
    if stream is None:
        sink.append(b"")
        return
    cap = max(0, int(limit_bytes)) + 1
    collected = bytearray()
    chunk_size = 8192
    try:
        while True:
            chunk = stream.read(chunk_size)
            if not chunk:
                break
            if len(collected) < cap:
                need = cap - len(collected)
                collected.extend(chunk[:need])
    except Exception:
        pass
    finally:
        sink.append(bytes(collected))
        try:
            stream.close()
        except Exception:
            pass


def run_sandboxed(
    command: str,
    args: Optional[List[str]] = None,
    timeout: float = 10.0,
    cwd: Optional[str] = None,
    env_extra_keys: Optional[List[str]] = None,
    max_output_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES,
    *,
    profile: Optional[SandboxProfile] = None,
    extra_vars: Optional[Dict[str, str]] = None,
    require_job: bool = False,
) -> SandboxResult:
    """一次性 OS 沙箱执行（支持 Win32 Job Object 与 POSIX rlimit）。"""
    prof = profile or SandboxProfile(timeout_seconds=timeout, max_output_bytes=max_output_bytes)
    effective_timeout = min(float(timeout), float(prof.timeout_seconds)) if profile else float(timeout)
    effective_max_out = min(int(max_output_bytes), int(prof.max_output_bytes)) if profile else int(max_output_bytes)

    if cwd:
        try:
            sensitive_reason = check_sensitive_path_access(cwd)
        except (PermissionError, ValueError) as exc:
            return SandboxResult(
                stderr=f"blocked_sensitive_cwd:{exc}",
                exit_code=126,
                job_enforced=False,
                policy=prof.policy.value,
            )
        if sensitive_reason:
            return SandboxResult(
                stderr=f"blocked_sensitive_cwd:{sensitive_reason}",
                exit_code=126,
                job_enforced=False,
                policy=prof.policy.value,
            )

    env = sandbox_env(env_extra_keys, extra_vars=extra_vars)
    env["GREEN_SANDBOX_POLICY"] = prof.policy.value
    if not prof.allow_network:
        # Defense-in-depth proxy blackhole for stdlib/httpx clients
        env["NO_PROXY"] = ""
        env["HTTP_PROXY"] = "http://127.0.0.1:9"
        env["HTTPS_PROXY"] = "http://127.0.0.1:9"

    cmd = [command] + list(args or [])
    effective_cpu_seconds = (
        prof.max_cpu_seconds
        if prof.max_cpu_seconds is not None
        else max(effective_timeout * 2.0, 5.0)
    )
    job = (
        Win32JobObject(
            max_memory_bytes=prof.max_memory_bytes,
            max_active_processes=prof.max_active_processes,
            max_cpu_seconds=effective_cpu_seconds,
        )
        if os.name == "nt"
        else None
    )
    job_enforced = os.name == "posix"

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **sandbox_popen_kwargs(cwd=cwd, env=env, max_memory_bytes=prof.max_memory_bytes),
        )
        if job is not None and job.active:
            job_enforced = job.assign(proc.pid)
        if require_job and os.name == "nt" and not job_enforced:
            _kill(proc)
            if job is not None:
                job.terminate_and_close()
            return SandboxResult(
                stderr="sandbox_job_enforce_failed",
                exit_code=-1,
                timed_out=False,
                job_enforced=False,
                policy=prof.policy.value,
            )

        out_sink: List[bytes] = []
        err_sink: List[bytes] = []
        t_out = threading.Thread(
            target=_read_bounded_stream,
            args=(proc.stdout, effective_max_out, out_sink),
            daemon=True,
        )
        t_err = threading.Thread(
            target=_read_bounded_stream,
            args=(proc.stderr, effective_max_out, err_sink),
            daemon=True,
        )
        t_out.start()
        t_err.start()
        try:
            notify_calc_started()
            proc.wait(timeout=effective_timeout)
            t_out.join(timeout=2.0)
            t_err.join(timeout=2.0)
            out_bytes = out_sink[0] if out_sink else b""
            err_bytes = err_sink[0] if err_sink else b""
            return SandboxResult(
                stdout=out_bytes[:effective_max_out].decode("utf-8", "replace"),
                stderr=err_bytes[:effective_max_out].decode("utf-8", "replace"),
                exit_code=proc.returncode,
                job_enforced=job_enforced,
                policy=prof.policy.value,
            )
        except subprocess.TimeoutExpired:
            if job is not None:
                job.terminate_and_close()
            _kill(proc)
            t_out.join(timeout=0.5)
            t_err.join(timeout=0.5)
            return SandboxResult(
                stderr=f"执行超时(>{effective_timeout}s),已强杀进程树",
                exit_code=-1,
                timed_out=True,
                job_enforced=job_enforced,
                policy=prof.policy.value,
            )
    except FileNotFoundError:
        return SandboxResult(stderr=f"命令不存在: {command}", exit_code=127, policy=prof.policy.value)
    except Exception as e:
        return SandboxResult(stderr=f"沙箱执行失败: {e}", exit_code=126, policy=prof.policy.value)
    finally:
        if job is not None and job.handle:
            # Terminate any lingering grandchild processes and close handle cleanly
            job.terminate_and_close()


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
    except Exception:
        pass
    try:
        proc.wait(timeout=1)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


__all__ = [
    "SandboxPolicy",
    "ApprovalPolicy",
    "SandboxProfile",
    "SandboxResult",
    "Win32JobObject",
    "JOB_OBJECT_LIMIT_JOB_TIME",
    "JOB_OBJECT_LIMIT_ACTIVE_PROCESS",
    "JOB_OBJECT_LIMIT_PROCESS_MEMORY",
    "JOB_OBJECT_LIMIT_JOB_MEMORY",
    "JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE",
    "check_sensitive_path_access",
    "sandbox_env",
    "sandbox_popen_kwargs",
    "run_sandboxed",
]
