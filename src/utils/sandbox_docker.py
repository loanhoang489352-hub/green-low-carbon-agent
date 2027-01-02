"""
P1 容器化沙箱执行器抽象层 (`SandboxExecutor` / `LocalJobExecutor` / `DockerContainerExecutor`)

提供统一的沙箱执行抽象，支持通过 `GREEN_AGENT_SANDBOX_BACKEND` (`local` | `docker`) 灰度切换：
- `LocalJobExecutor`: 复用 `run_sandboxed`（Win32 Job Object / POSIX rlimit）并拦截敏感目录挂载/工作目录；
- `DockerContainerExecutor`: 构造无特权、只读根文件系统、断网、drop ALL capabilities、no-new-privileges、
  nobody (`65534:65534`)、CPU/内存/PID 限额与 noexec tmpfs 的一次性容器命令，并强制校验 5 大安全基线
  （任何缺失或危险覆盖如 `--privileged` / `--cap-add` / `--pids-limit=-1` 立即 fail-closed 抛出
  `DockerSecurityConfigError`，绝不静默降级到宿主机）；
- `is_docker_available()`: 快速缓存探测本机 Docker daemon 是否可达（绝不主动拉起 Docker Desktop）；
- `get_sandbox_executor()`: 根据配置选择执行器；当请求 `docker` 但 daemon 不可达时，支持
  `require_container=True` fail-closed 或安全降级到 `LocalJobExecutor`（携带 `fallback_reason`）。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import os
from pathlib import Path
import shutil
import subprocess
from typing import Dict, List, Optional, Sequence
import uuid

from utils.sandbox import (
    SandboxProfile,
    SandboxResult,
    check_sensitive_path_access,
    run_sandboxed, notify_calc_started,
    sandbox_env,
)

_DEFAULT_DOCKER_IMAGE = "python:3.12-slim"
_DOCKER_AVAILABLE_CACHE: Optional[bool] = None


class DockerSecurityConfigError(ValueError):
    """Docker 容器沙箱安全基线缺失或存在危险参数覆盖时抛出（严禁静默降级到宿主机）。"""


def _check_mount_host_dir(mount_host_dir: str) -> None:
    """拒绝将 `.env`、`data-prod`、`.git/config` 或包含凭据的宿主机目录挂载进容器。"""
    reason = check_sensitive_path_access(mount_host_dir)
    if reason:
        raise PermissionError(f"blocked_sensitive_mount:{reason}")
    try:
        p = Path(mount_host_dir)
        if p.exists() and p.is_dir():
            for forbidden_child in (".env", "data-prod"):
                if (p / forbidden_child).exists():
                    raise PermissionError(f"blocked_sensitive_mount_contains:{forbidden_child}")
    except PermissionError:
        raise
    except Exception:
        pass


def validate_docker_command(cmd: Sequence[str], *, allow_network: bool = False) -> None:
    """强制审计 `docker run` 命令的 5 大安全基线与禁止参数（CE-8.4）。

    5 大必选基线：
      1. `--read-only`
      2. `--cap-drop=ALL`
      3. `--security-opt=no-new-privileges`
      4. 非 root `--user`（禁止 0 / root / 0:0）
      5. 正数 `--pids-limit=<N>`（N > 0，禁止 -1 / 0）与 `--memory` / `--cpus`（且断网模式必含 `--network=none`）
    """
    tokens = [str(t) for t in cmd]
    if len(tokens) < 3 or tokens[1] != "run":
        raise DockerSecurityConfigError("invalid_docker_run_command")

    # Extract docker options (stop at image token, which is the first non-option after "run" not consumed by a flag)
    _FLAGS_WITH_VALUE = frozenset({
        "--user", "-u", "--tmpfs", "-v", "--volume", "-w", "--workdir",
        "-e", "--env", "--network", "--net", "--cap-drop", "--cap-add",
        "--security-opt", "--cpus", "--memory", "-m", "--pids-limit", "--pid",
        "--name",
    })
    opts: List[str] = []
    i = 2
    while i < len(tokens):
        tok = tokens[i]
        if not tok.startswith("-"):
            break
        opts.append(tok)
        if tok in _FLAGS_WITH_VALUE and i + 1 < len(tokens):
            opts.append(tokens[i + 1])
            i += 2
        else:
            i += 1

    has_read_only = False
    has_cap_drop_all = False
    has_no_new_priv = False
    has_network_none = False
    user_vals: List[str] = []
    pids_vals: List[str] = []
    mem_vals: List[str] = []
    cpus_vals: List[str] = []

    j = 0
    while j < len(opts):
        tok = opts[j]
        low = tok.lower()
        next_val = opts[j + 1] if (tok in _FLAGS_WITH_VALUE and j + 1 < len(opts)) else None

        # Forbidden flags / dangerous overrides
        if low == "--privileged" or low.startswith("--privileged="):
            raise DockerSecurityConfigError("forbidden_flag:--privileged")
        if low == "--cap-add" or low.startswith("--cap-add="):
            raise DockerSecurityConfigError(f"forbidden_flag:{tok}")
        if low in ("--network=host", "--net=host", "--pid=host", "--ipc=host", "--userns=host"):
            raise DockerSecurityConfigError(f"forbidden_flag:{tok}")
        if low in ("--network", "--net") and next_val and next_val.lower() == "host":
            raise DockerSecurityConfigError("forbidden_flag:--network=host")
        if low == "--pid" and next_val and next_val.lower() == "host":
            raise DockerSecurityConfigError("forbidden_flag:--pid=host")
        if low.startswith("--security-opt=") and ("unconfined" in low):
            raise DockerSecurityConfigError(f"forbidden_flag:{tok}")
        if low == "--security-opt" and next_val and "unconfined" in next_val.lower():
            raise DockerSecurityConfigError(f"forbidden_flag:--security-opt={next_val}")

        # Required baseline detection
        if low == "--read-only":
            has_read_only = True
        elif low == "--cap-drop=all" or (low == "--cap-drop" and next_val and next_val.lower() == "all"):
            has_cap_drop_all = True
        elif low == "--security-opt=no-new-privileges" or (
            low == "--security-opt" and next_val and next_val.lower() == "no-new-privileges"
        ):
            has_no_new_priv = True
        elif low == "--network=none" or (low == "--network" and next_val and next_val.lower() == "none"):
            has_network_none = True
        elif low in ("--user", "-u") and next_val is not None:
            user_vals.append(next_val.strip().lower())
        elif low.startswith("--user="):
            user_vals.append(low.split("=", 1)[1].strip())
        elif low == "--pids-limit" and next_val is not None:
            pids_vals.append(next_val.strip())
        elif low.startswith("--pids-limit="):
            pids_vals.append(low.split("=", 1)[1].strip())
        elif low in ("--memory", "-m") and next_val is not None:
            mem_vals.append(next_val.strip())
        elif low.startswith("--memory="):
            mem_vals.append(low.split("=", 1)[1].strip())
        elif low == "--cpus" and next_val is not None:
            cpus_vals.append(next_val.strip())
        elif low.startswith("--cpus="):
            cpus_vals.append(low.split("=", 1)[1].strip())

        j += 2 if (tok in _FLAGS_WITH_VALUE and next_val is not None) else 1

    if not has_read_only:
        raise DockerSecurityConfigError("missing_baseline:--read-only")
    if not has_cap_drop_all:
        raise DockerSecurityConfigError("missing_baseline:--cap-drop=ALL")
    if not has_no_new_priv:
        raise DockerSecurityConfigError("missing_baseline:--security-opt=no-new-privileges")
    if not allow_network and not has_network_none:
        raise DockerSecurityConfigError("missing_baseline:--network=none")

    if not user_vals:
        raise DockerSecurityConfigError("missing_baseline:--user")
    for u in user_vals:
        uid = u.split(":", 1)[0]
        if uid in ("", "0", "root"):
            raise DockerSecurityConfigError(f"forbidden_root_user:{u}")

    if not pids_vals:
        raise DockerSecurityConfigError("missing_baseline:--pids-limit")
    for pv in pids_vals:
        try:
            pval = int(pv)
        except ValueError as exc:
            raise DockerSecurityConfigError(f"invalid_pids_limit:{pv}") from exc
        if pval <= 0:
            raise DockerSecurityConfigError(f"forbidden_pids_limit:{pv}")

    if not mem_vals:
        raise DockerSecurityConfigError("missing_baseline:--memory")
    if not cpus_vals:
        raise DockerSecurityConfigError("missing_baseline:--cpus")
    for cv in cpus_vals:
        try:
            if float(cv) <= 0:
                raise DockerSecurityConfigError(f"forbidden_cpus:{cv}")
        except ValueError as exc:
            raise DockerSecurityConfigError(f"invalid_cpus:{cv}") from exc


class SandboxExecutor(ABC):
    """沙箱执行器统一抽象接口。"""

    backend_name: str = "abstract"
    fallback_reason: Optional[str] = None

    @abstractmethod
    def run(
        self,
        command: str,
        args: Optional[List[str]] = None,
        *,
        profile: Optional[SandboxProfile] = None,
        cwd: Optional[str] = None,
        extra_vars: Optional[Dict[str, str]] = None,
    ) -> SandboxResult:
        """在受控沙箱中执行一次性命令并返回 `SandboxResult`。"""


class LocalJobExecutor(SandboxExecutor):
    """本机 OS 作业对象 / rlimit 沙箱执行器（包装 `run_sandboxed`）。"""

    backend_name: str = "local"

    def __init__(self, *, fallback_reason: Optional[str] = None) -> None:
        self.fallback_reason = fallback_reason

    def run(
        self,
        command: str,
        args: Optional[List[str]] = None,
        *,
        profile: Optional[SandboxProfile] = None,
        cwd: Optional[str] = None,
        extra_vars: Optional[Dict[str, str]] = None,
    ) -> SandboxResult:
        prof = profile or SandboxProfile()
        if cwd:
            reason = check_sensitive_path_access(cwd)
            if reason:
                return SandboxResult(
                    stderr=f"blocked_sensitive_cwd:{reason}",
                    exit_code=126,
                    job_enforced=False,
                    policy=prof.policy.value,
                )
        return run_sandboxed(
            command,
            args,
            timeout=prof.timeout_seconds,
            cwd=cwd,
            max_output_bytes=prof.max_output_bytes,
            profile=prof,
            extra_vars=extra_vars,
        )


class DockerContainerExecutor(SandboxExecutor):
    """无特权只读 Docker 容器执行器（P1 强隔离底座）。"""

    backend_name: str = "docker"

    def __init__(
        self,
        *,
        image: Optional[str] = None,
        docker_bin: str = "docker",
        cpus: str = "1",
        pids_limit: int = 64,
        tmpfs_size: str = "64m",
        user: str = "65534:65534",
        extra_docker_args: Optional[List[str]] = None,
    ) -> None:
        self.image = (
            image
            or os.environ.get("GREEN_AGENT_SANDBOX_DOCKER_IMAGE", "").strip()
            or _DEFAULT_DOCKER_IMAGE
        )
        self.docker_bin = docker_bin
        self.cpus = str(cpus)
        self.pids_limit = int(pids_limit)
        self.tmpfs_size = str(tmpfs_size)
        self.user = str(user)
        self.extra_docker_args = list(extra_docker_args or [])
        self.fallback_reason = None

    def build_docker_command(
        self,
        command: str,
        args: Optional[List[str]] = None,
        *,
        profile: Optional[SandboxProfile] = None,
        mount_host_dir: Optional[str] = None,
        extra_vars: Optional[Dict[str, str]] = None,
        extra_docker_args: Optional[List[str]] = None,
        container_name: Optional[str] = None,
    ) -> List[str]:
        """构造强制加固的无特权 `docker run` 命令参数列表，并做基线完整性自检。"""
        prof = profile or SandboxProfile()
        mem_mb = max(64, int(prof.max_memory_bytes) // (1024 * 1024))
        cname = container_name or f"green-sbx-{uuid.uuid4().hex[:8]}"

        cmd: List[str] = [
            self.docker_bin,
            "run",
            "--rm",
            "--name",
            cname,
        ]
        if not prof.allow_network:
            cmd.append("--network=none")
        cmd.extend([
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--user",
            self.user,
            f"--cpus={self.cpus}",
            f"--memory={mem_mb}m",
            f"--pids-limit={self.pids_limit}",
            "--tmpfs",
            f"/tmp:rw,noexec,nosuid,size={self.tmpfs_size}",
        ])

        combined_extra = list(self.extra_docker_args) + list(extra_docker_args or [])
        if combined_extra:
            cmd.extend(combined_extra)

        if mount_host_dir:
            _check_mount_host_dir(mount_host_dir)
            cmd.extend(["-v", f"{mount_host_dir}:/workspace:ro", "-w", "/workspace"])

        for k, v in (extra_vars or {}).items():
            if v is not None:
                cmd.extend(["-e", f"{k}={v}"])

        cmd.append(self.image)
        cmd.append(command)
        cmd.extend(list(args or []))

        # Hard fail-closed baseline verification before returning or executing
        validate_docker_command(cmd, allow_network=prof.allow_network)
        return cmd

    def _force_remove_container(self, container_name: str) -> None:
        """强制清理超时或残留的临时容器（静默忽略已退出/已删除错误）。"""
        if not container_name:
            return
        kwargs = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "timeout": 5.0,
            "env": sandbox_env(),
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            subprocess.run([self.docker_bin, "rm", "-f", container_name], **kwargs)
        except Exception:
            pass

    def run(
        self,
        command: str,
        args: Optional[List[str]] = None,
        *,
        profile: Optional[SandboxProfile] = None,
        cwd: Optional[str] = None,
        extra_vars: Optional[Dict[str, str]] = None,
    ) -> SandboxResult:
        prof = profile or SandboxProfile()
        container_name = f"green-sbx-{uuid.uuid4().hex[:8]}"
        # DockerSecurityConfigError MUST propagate (never silently fall back to host!)
        try:
            docker_cmd = self.build_docker_command(
                command,
                args,
                profile=prof,
                mount_host_dir=cwd,
                extra_vars=extra_vars,
                container_name=container_name,
            )
        except PermissionError as exc:
            return SandboxResult(
                stderr=str(exc),
                exit_code=126,
                job_enforced=False,
                policy=prof.policy.value,
            )

        popen_kwargs = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "env": sandbox_env(),
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

        proc_started = False
        cleaned_up = False
        try:
            proc = subprocess.Popen(docker_cmd, **popen_kwargs)
            proc_started = True
            try:
                notify_calc_started()
                out, err = proc.communicate(timeout=prof.timeout_seconds)
                return SandboxResult(
                    stdout=out.decode("utf-8", "replace")[: prof.max_output_bytes],
                    stderr=err.decode("utf-8", "replace")[: prof.max_output_bytes],
                    exit_code=proc.returncode,
                    job_enforced=True,
                    policy=prof.policy.value,
                )
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except Exception:
                    pass
                self._force_remove_container(container_name)
                cleaned_up = True
                return SandboxResult(
                    stderr=f"容器执行超时(>{prof.timeout_seconds}s)",
                    exit_code=-1,
                    timed_out=True,
                    job_enforced=True,
                    policy=prof.policy.value,
                )
        except FileNotFoundError:
            return SandboxResult(
                stderr=f"Docker CLI 不存在: {self.docker_bin}",
                exit_code=127,
                job_enforced=False,
                policy=prof.policy.value,
            )
        except Exception as exc:
            return SandboxResult(
                stderr=f"容器沙箱执行失败: {exc}",
                exit_code=126,
                job_enforced=False,
                policy=prof.policy.value,
            )
        finally:
            if proc_started and not cleaned_up:
                self._force_remove_container(container_name)


def is_docker_available(*, force_refresh: bool = False, timeout: float = 2.0) -> bool:
    """快速探测 Docker daemon 是否已启动且可达（不会启动 Docker Desktop）。"""
    global _DOCKER_AVAILABLE_CACHE
    if _DOCKER_AVAILABLE_CACHE is not None and not force_refresh:
        return _DOCKER_AVAILABLE_CACHE

    docker_path = shutil.which("docker")
    if not docker_path:
        _DOCKER_AVAILABLE_CACHE = False
        return False

    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": timeout,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

    try:
        res = subprocess.run(
            [docker_path, "info", "--format", "{{.ServerVersion}}"],
            **kwargs,
        )
        ok = res.returncode == 0 and bool((res.stdout or b"").strip())
    except Exception:
        ok = False

    _DOCKER_AVAILABLE_CACHE = ok
    return ok


def reset_docker_availability_cache() -> None:
    """重置 Docker 可用性探测缓存（供测试或运行时刷新使用）。"""
    global _DOCKER_AVAILABLE_CACHE
    _DOCKER_AVAILABLE_CACHE = None


def get_sandbox_executor(
    backend: Optional[str] = None,
    *,
    require_container: bool = False,
    docker_image: Optional[str] = None,
) -> SandboxExecutor:
    """根据 `backend` 参数或环境变量 `GREEN_AGENT_SANDBOX_BACKEND` 返回沙箱执行器。"""
    selected = (
        backend
        if backend is not None
        else os.environ.get("GREEN_AGENT_SANDBOX_BACKEND", "local")
    ).strip().lower()

    if selected in ("disabled", "none", "off"):
        raise RuntimeError(f"sandbox_disabled: backend={selected}")

    if selected == "docker":
        if is_docker_available():
            return DockerContainerExecutor(image=docker_image)
        if require_container:
            raise RuntimeError(
                "docker_sandbox_unavailable: Docker daemon is unreachable and require_container=True"
            )
        return LocalJobExecutor(fallback_reason="docker_daemon_unreachable")

    if selected in ("", "local"):
        if require_container:
            raise RuntimeError(
                "docker_sandbox_unavailable: local backend refused when require_container=True"
            )
        return LocalJobExecutor()

    if require_container:
        raise ValueError(f"unsupported_sandbox_backend:{selected}")
    return LocalJobExecutor(fallback_reason=f"unsupported_backend:{selected}")


__all__ = [
    "DockerSecurityConfigError",
    "SandboxExecutor",
    "LocalJobExecutor",
    "DockerContainerExecutor",
    "validate_docker_command",
    "is_docker_available",
    "reset_docker_availability_cache",
    "get_sandbox_executor",
]
