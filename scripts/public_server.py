"""Control an isolated, loopback-only public instance and its HTTPS tunnel.

No development database is copied. Only this supervisor's child processes are
stopped; occupied ports and unrelated services are never killed.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parent.parent
RUNTIME = ROOT / ".public-run"
STATE = RUNTIME / "state.json"
PREPARED = RUNTIME / "release.json"
STOP = RUNTIME / "stop.json"
PROD_ENV = ROOT / ".env.prod"
PROD_DATA = ROOT / "data-prod"
PORT = 8001
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
DOWNLOADED_CLOUDFLARED = RUNTIME / "cloudflared" / "cloudflared.exe"
CLOUDFLARED = (DOWNLOADED_CLOUDFLARED if DOWNLOADED_CLOUDFLARED.is_file()
              else ROOT / "scripts" / "cloudflared" / "cloudflared.exe")
ASSETS = ("src", "web", "plugins", "knowledge_base", "config", "skills")
TUNNEL_CONFIG = RUNTIME / "cloudflared-config.yml"
CONFIG_KEYS = {
    "API_PROVIDER", "API_MODEL", "OPENAI_API_KEY", "DEEPSEEK_API_KEY",
    "ANTHROPIC_API_KEY", "MINIMAX_API_KEY", "QWEN_API_KEY", "GLM_API_KEY",
    "DOUBAO_API_KEY", "BAIDU_API_KEY", "ALI_API_KEY", "OPENROUTER_API_KEY",
    "AMAP_API_KEY", "AMAP_WEB_KEY", "AMAP_JS_KEY", "AMAP_SECURITY_CODE", "AMAP_JS_SECURITY",
    "GAODE_API_KEY", "GAODE_WEB_KEY", "GAODE_JS_KEY", "GAODE_SECURITY_CODE",
    "HUGGINGFACE_TOKEN", "HF_TOKEN", "TAVILY_API_KEY", "WEATHER_API_KEY",
    "USE_LANGGRAPH", "LANGGRAPH_MODE", "USE_REACT", "UNDERSTANDING_MODE",
    "JEV_ROUTING_MODE", "JEV_PROVIDER", "JEV_MODEL", "JEV_API_KEY",
    "JEV_CONFIDENCE_THRESHOLD", "JEV_MIN_CONFIDENCE", "JEV_TIMEOUT_SECONDS", "JEV_BASE_URL",
    "LLM_TIMEOUT_SECONDS", "LLM_MAX_RETRIES", "LLM_TEMPERATURE", "REGISTRATION_OPEN", "INVITE_CODE",
    "RAG_EMBEDDING_MODEL", "RAG_VECTOR_STORE", "RAG_ENABLE_RERANKER",
}
PLACEHOLDERS = ("__set_me__", "your_api_key", "your-api-key", "sk-xxx",
                "changeme", "placeholder", "todo")


def read_env(path: Path) -> dict[str, str]:
    from dotenv import dotenv_values
    return {k: v for k, v in dotenv_values(path).items() if k and v is not None}


class PublicStateUnavailable(RuntimeError):
    code = "PUBLIC_STATE_UNAVAILABLE"

    def __init__(self):
        super().__init__(self.code + ": Runtime state cannot be verified.")


def write_json(path: Path, value: dict) -> None:
    serialized = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A reader (or antivirus) can briefly hold state.json without rename sharing
    # on Windows. A fixed temp name also races concurrent writers. Neither a
    # short read lock nor another writer should kill a healthy supervisor.
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open("w", encoding="utf-8") as stream:
            stream.write(serialized)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(12):
            try:
                tmp.replace(path)
                return
            except PermissionError:
                if attempt == 11:
                    raise
                time.sleep(min(0.02 * (attempt + 1), 0.2))
    finally:
        tmp.unlink(missing_ok=True)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if path == STATE and (not isinstance(value, dict) or not value):
            raise PublicStateUnavailable()
        return value if isinstance(value, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        if path == STATE:
            raise PublicStateUnavailable() from None
        return {}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _windows_kernel():
    """Declare pointer-safe Win32 signatures for query and termination handles."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD,
                                                wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.TerminateProcess.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel


def _windows_handle_identity(kernel, handle, pid: int) -> dict | None:
    """Read a live process's identity from an already opened process object."""
    from ctypes import wintypes
    if kernel.WaitForSingleObject(handle, 0) != 0x102:
        return None
    created, exited, system, user = (wintypes.FILETIME() for _ in range(4))
    if not kernel.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                  ctypes.byref(system), ctypes.byref(user)):
        return None
    size = wintypes.DWORD(32768)
    buf = ctypes.create_unicode_buffer(size.value)
    if not kernel.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
        return None
    stamp = (created.dwHighDateTime << 32) | created.dwLowDateTime
    return {"pid": pid, "created": str(stamp), "exe": buf.value.lower()}


def process_identity(pid: int) -> dict | None:
    """PID plus OS creation time and executable prevents signalling a reused PID."""
    if os.name != "nt":
        try:
            fields = Path(f"/proc/{pid}/stat").read_text().split(") ", 1)[1].split()
            return {"pid": pid, "created": fields[19],
                    "exe": str(Path(f"/proc/{pid}/exe").resolve())}
        except (OSError, IndexError):
            return None
    kernel = _windows_kernel()
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        return None
    try:
        return _windows_handle_identity(kernel, handle, pid)
    finally:
        kernel.CloseHandle(handle)


def identity_matches(identity: dict) -> bool:
    return bool(identity and process_identity(identity.get("pid", 0)) == identity)


def _valid_identity(identity: dict) -> bool:
    return bool(isinstance(identity, dict) and type(identity.get("pid")) is int
                and identity["pid"] > 0 and isinstance(identity.get("created"), str)
                and identity["created"] and isinstance(identity.get("exe"), str)
                and identity["exe"])


def terminate_owned_process(identity: dict) -> None:
    """Terminate only the recorded Windows process, checked using the same handle.

    A PID check followed by a second OpenProcess could target a reused PID. This
    handle pins the original process object through identity checks and exit wait.
    """
    if not _valid_identity(identity) or identity["pid"] == os.getpid():
        raise RuntimeError("Incomplete or unsafe app process identity; nothing was stopped.")
    if os.name != "nt":
        raise RuntimeError("Safe app-only restart is currently supported on Windows only.")
    kernel = _windows_kernel()
    handle = kernel.OpenProcess(0x0001 | 0x1000 | 0x100000, False, identity["pid"])
    if not handle:
        raise RuntimeError("Owned app process could not be opened; nothing was stopped.")
    try:
        if _windows_handle_identity(kernel, handle, identity["pid"]) != identity:
            raise RuntimeError("App process identity changed; nothing was stopped.")
        if not kernel.TerminateProcess(handle, 1):
            raise RuntimeError("Owned app termination failed; no replacement app was started.")
        if kernel.WaitForSingleObject(handle, 8000) != 0:
            raise RuntimeError("Owned app exit is still pending; no replacement app was started.")
    finally:
        kernel.CloseHandle(handle)


def _windows_process_parents() -> dict[int, int]:
    """Capture parent relationships without commands or process command lines."""
    from ctypes import wintypes
    kernel = _windows_kernel()

    class ProcessEntry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

    kernel.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel.Process32FirstW.restype = wintypes.BOOL
    kernel.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(ProcessEntry))
    kernel.Process32NextW.restype = wintypes.BOOL
    snapshot = kernel.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        raise RuntimeError("Process parent snapshot failed; nothing was stopped.")
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        parents = {}
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        if not more:
            raise RuntimeError("Process parent snapshot could not be read; nothing was stopped.")
        while more:
            parents[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
        if ctypes.get_last_error() != 18:  # ERROR_NO_MORE_FILES is the only complete-snapshot end.
            raise RuntimeError("Process parent snapshot was incomplete; nothing was stopped.")
        return parents
    finally:
        kernel.CloseHandle(snapshot)


def _windows_listener_pids(port: int) -> set[int]:
    """Read exact IPv4 listener owners via IP Helper, without killing by port."""
    from ctypes import wintypes

    class TcpOwner(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in
                    ("state", "local_address", "local_port", "remote_address", "remote_port", "pid")]

    api = ctypes.WinDLL("iphlpapi", use_last_error=True)
    api.GetExtendedTcpTable.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
                                       wintypes.BOOL, wintypes.ULONG, ctypes.c_int, wintypes.ULONG)
    api.GetExtendedTcpTable.restype = wintypes.DWORD
    size = wintypes.DWORD()
    code = api.GetExtendedTcpTable(None, ctypes.byref(size), False, socket.AF_INET, 3, 0)
    if code not in (0, 122) or size.value < ctypes.sizeof(wintypes.DWORD):
        raise RuntimeError("Listener ownership query failed; nothing was stopped.")
    buffer = ctypes.create_string_buffer(size.value)
    if api.GetExtendedTcpTable(buffer, ctypes.byref(size), False, socket.AF_INET, 3, 0) != 0:
        raise RuntimeError("Listener ownership changed; nothing was stopped.")
    count = wintypes.DWORD.from_buffer(buffer).value
    if 4 + count * ctypes.sizeof(TcpOwner) > size.value:
        raise RuntimeError("Listener ownership table is invalid; nothing was stopped.")
    owners = set()
    for index in range(count):
        row = TcpOwner.from_buffer(buffer, 4 + index * ctypes.sizeof(TcpOwner))
        address = socket.inet_ntoa(struct.pack("<I", row.local_address))
        if socket.ntohs(row.local_port & 0xFFFF) == port and address == "127.0.0.1":
            owners.add(int(row.pid))
    return owners


def _windows_pause_process(handle, *, suspend: bool) -> None:
    from ctypes import wintypes
    library = ctypes.WinDLL("ntdll", use_last_error=True)
    method = library.NtSuspendProcess if suspend else library.NtResumeProcess
    method.argtypes = (wintypes.HANDLE,)
    method.restype = ctypes.c_long
    if method(handle) < 0:
        raise RuntimeError("Owned launcher pause/resume failed.")


def stop_owned_app(identity: dict, *, require_listener: bool = True) -> None:
    """Stop the saved app and its uniquely verified venv backend, preserving the tunnel.

    Windows venv python.exe may redirect to a base Python child. Bind both opened
    process objects to the recorded launcher, their creation times, executable,
    Toolhelp parent relationship, and the exact loopback listener before stopping.
    """
    if os.name != "nt" or not _valid_identity(identity) or identity["pid"] == os.getpid():
        raise RuntimeError("Safe owned app stop requires a complete Windows process identity.")
    kernel = _windows_kernel()
    handles = []
    paused = False
    access = 0x0001 | 0x1000 | 0x100000
    if not require_listener:
        # NtSuspendProcess/NtResumeProcess require PROCESS_SUSPEND_RESUME.
        access |= 0x0800
    launcher = kernel.OpenProcess(access, False, identity["pid"])
    if not launcher:
        raise RuntimeError("Owned app launcher is unavailable; nothing was stopped.")
    handles.append(launcher)
    try:
        if _windows_handle_identity(kernel, launcher, identity["pid"]) != identity:
            raise RuntimeError("Owned app launcher identity changed; nothing was stopped.")
        if not require_listener:
            # This branch is reserved for a supervisor's known Popen app child.
            # Freeze startup before discovering children, so an unbound launcher
            # cannot create an unseen backend after a process snapshot.
            _windows_pause_process(launcher, suspend=True)
            paused = True
        owners = _windows_listener_pids(PORT)
        expected = str(Path(getattr(sys, "_base_executable", sys.executable)).resolve()).lower()
        parents = _windows_process_parents()
        candidates = []
        for pid, parent in parents.items():
            if parent == identity["pid"]:
                candidate = process_identity(pid)
                if candidate and candidate.get("exe") == expected:
                    candidates.append(pid)
        if len(candidates) > 1:
            raise RuntimeError("Multiple app backends exist; nothing was stopped.")
        if len(owners) > 1 or (require_listener and not owners):
            raise RuntimeError("No unique owned app listener was found; nothing was stopped.")
        owner = next(iter(owners)) if owners else (candidates[0] if candidates else identity["pid"])
        backend = launcher
        if owner != identity["pid"]:
            if parents.get(owner) != identity["pid"]:
                raise RuntimeError("Listener is not the recorded app's direct child; nothing was stopped.")
            backend = kernel.OpenProcess(access, False, owner)
            if not backend:
                raise RuntimeError("Owned app backend is unavailable; nothing was stopped.")
            handles.append(backend)
            backend_identity = _windows_handle_identity(kernel, backend, owner)
            if (not backend_identity or backend_identity["exe"] != expected
                    or int(backend_identity["created"]) < int(identity["created"])):
                raise RuntimeError("Owned app backend identity changed; nothing was stopped.")
            # Recheck parent and listener while the launcher/backend objects are pinned.
            if (_windows_process_parents().get(owner) != identity["pid"]
                    or _windows_listener_pids(PORT) != owners):
                raise RuntimeError("Owned backend relationship changed; nothing was stopped.")
        if not kernel.TerminateProcess(backend, 1):
            raise RuntimeError("Owned app backend termination failed; no replacement was started.")
        if kernel.WaitForSingleObject(backend, 8000) != 0:
            raise RuntimeError("Owned app backend exit is pending; no replacement was started.")
        if backend != launcher and kernel.WaitForSingleObject(launcher, 0) == 0x102:
            if not kernel.TerminateProcess(launcher, 1) or kernel.WaitForSingleObject(launcher, 8000) != 0:
                raise RuntimeError("Owned app launcher exit is pending; no replacement was started.")
    finally:
        try:
            if paused and kernel.WaitForSingleObject(launcher, 0) == 0x102:
                _windows_pause_process(launcher, suspend=False)
        finally:
            for handle in reversed(handles):
                kernel.CloseHandle(handle)


def port_open() -> bool:
    with socket.socket() as connection:
        connection.settimeout(0.3)
        return connection.connect_ex(("127.0.0.1", PORT)) == 0


def ready() -> bool:
    try:
        with build_opener(ProxyHandler({})).open(
            f"http://127.0.0.1:{PORT}/api/ready", timeout=2
        ) as response:
            return response.status == 200 and json.load(response).get("ready") is True
    except Exception:
        return False


def edge_ready() -> bool:
    try:
        with build_opener(ProxyHandler({})).open("http://127.0.0.1:20249/ready", timeout=2) as response:
            return response.status == 200 and json.load(response).get("readyConnections", 0) > 0
    except Exception:
        return False


class TunnelWatchdog:
    """Monotonic connection health and bounded retry policy, independent of processes."""

    def __init__(self, startup_grace: float = 45, disconnected_timeout: float = 30,
                 retry_min: float = 30, retry_max: float = 60):
        self.startup_grace = startup_grace
        self.disconnected_timeout = disconnected_timeout
        self.retry_min = retry_min
        self.retry_max = retry_max
        self.started_at: float | None = None
        self.disconnected_since: float | None = None
        self.retry_at = 0.0
        self.consecutive_failures = 0
        self.last_failure: str | None = None

    def can_start(self, now: float) -> bool:
        return now >= self.retry_at

    def started(self, now: float) -> None:
        self.started_at = now
        self.disconnected_since = now

    def failure_reason(self, now: float, *, connected: bool, alive: bool) -> str | None:
        if not alive:
            return "process_exited"
        if connected:
            self.disconnected_since = None
            self.consecutive_failures = 0
            self.retry_at = now
            return None
        if self.disconnected_since is None:
            self.disconnected_since = now
        if self.started_at is None or now - self.started_at < self.startup_grace:
            return None
        if now - self.disconnected_since >= self.disconnected_timeout:
            return "no_ready_connections"
        return None

    def failed(self, now: float, reason: str) -> None:
        self.consecutive_failures += 1
        # The exponent is capped as well, even after a prolonged network outage.
        delay = min(self.retry_max, self.retry_min * 2 ** min(self.consecutive_failures - 1, 1))
        self.retry_at = now + delay
        self.started_at = None
        self.disconnected_since = None
        self.last_failure = reason


_ignore_runtime_files = shutil.ignore_patterns(
    "__pycache__", "*.pyc", "*.db", "*.db-*", "*.sqlite*", ".env*", "*.log", "*.bak"
)


def _ignore_release_files(directory, names):
    ignored = _ignore_runtime_files(directory, names)
    # Legacy caches and generated reports under src/data belong to no release.
    # Keep legitimate assets such as src/<module>/data.
    if Path(directory) == ROOT / "src":
        ignored.update(name for name in names if name.casefold() == "data")
    return ignored


def prepare() -> dict:
    """Create a new immutable asset snapshot and an independent secret config."""
    read_json(STATE)
    if not PYTHON.is_file() or not CLOUDFLARED.is_file():
        raise RuntimeError("Project .venv Python and scripts/cloudflared/cloudflared.exe are required.")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if not PROD_ENV.exists():
        source = read_env(ROOT / ".env")
        values = {k: v for k, v in source.items() if k in CONFIG_KEYS and v.strip()
                  and not any(p in v.lower() for p in PLACEHOLDERS)}
        # Credentials copied here are only provider/config credentials, never
        # account databases, personal keys, user profiles, messages or sessions.
        values.update({"ENV": "production", "DATA_DIR": str(PROD_DATA),
                       "DEBUG": "false", "STRICT_API_KEYS": "true",
                       "PUBLIC_GATEWAY": "true", "PUBLIC_CHAT_TRANSPORT": "polling",
                       "AUTH_ENABLED": "true", "RATE_LIMIT_ENABLED": "true",
                       "TRUSTED_PROXY_IPS": "127.0.0.1", "RATE_LIMIT_MAX": "180",
                       "CORS_ORIGINS": "", "LOG_LEVEL": "INFO"})
        content = "# Private production settings. Do not commit or share.\n"
        content += "\n".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in values.items()) + "\n"
        # Exclusive create: a concurrent prepare must never overwrite settings.
        with PROD_ENV.open("x", encoding="utf-8") as stream:
            stream.write(content)
    config = read_env(PROD_ENV)
    if config.get("ENV") != "production" or Path(config.get("DATA_DIR", "")).resolve() != PROD_DATA:
        raise RuntimeError(".env.prod must use ENV=production and this checkout's data-prod directory.")
    PROD_DATA.mkdir(parents=True, exist_ok=True)
    # Synced documents survive future code releases. Seed curated Markdown once;
    # subsequent updates write to this production-owned knowledge directory.
    prod_knowledge = PROD_DATA / "knowledge_base"
    if not prod_knowledge.exists():
        shutil.copytree(ROOT / "knowledge_base", prod_knowledge)
    release_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    release = RUNTIME / "releases" / release_id
    release.mkdir(parents=True)
    manifest = {}
    for asset in ASSETS:
        source = ROOT / asset
        if not source.is_dir():
            raise RuntimeError(f"Missing required runtime asset: {asset}")
        shutil.copytree(source, release / asset, ignore=_ignore_release_files)
    for name in ("requirements.txt", "LICENSE"):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, release / name)
    for path in sorted(release.rglob("*")):
        if path.is_file():
            manifest[str(path.relative_to(release)).replace("\\", "/")] = hashlib.sha256(path.read_bytes()).hexdigest()
    write_json(release / "manifest.json", {"created_at": utc_now(), "files": manifest})
    record = {"release": str(release), "release_id": release_id, "prepared_at": utc_now(),
              "data_dir": str(PROD_DATA), "port": PORT}
    write_json(PREPARED, record)
    return record


def child_environment() -> dict[str, str]:
    environment = os.environ.copy()
    # Do not inherit a development DATA_DIR, API key, mock mode or unsafe flag.
    for key in set(read_env(ROOT / ".env")) | CONFIG_KEYS | {
        "ENV", "ENV_FILE", "DATA_DIR", "LLM_MOCK", "INSECURE_SKIP_VERIFY",
        "SSL_CERT", "SSL_KEY", "AUTH_ENABLED", "AUTH_MODE", "SECURE_MODE",
        "PUBLIC_GATEWAY", "PUBLIC_CHAT_TRANSPORT", "STRICT_API_KEYS",
        "LLM_KEY_MASTER_SECRET", "TRUSTED_PROXY_IPS", "CORS_ORIGINS",
    }:
        environment.pop(key, None)
    environment.update(read_env(PROD_ENV))
    environment.update({"ENV_FILE": str(PROD_ENV), "DATA_DIR": str(PROD_DATA),
                        "KNOWLEDGE_BASE_DIR": str(PROD_DATA / "knowledge_base"),
                        "ENV": "production", "PUBLIC_GATEWAY": "true",
                        "PUBLIC_CHAT_TRANSPORT": "polling", "AUTH_ENABLED": "true",
                        "STRICT_API_KEYS": "true", "RATE_LIMIT_ENABLED": "true",
                        "TRUSTED_PROXY_IPS": "127.0.0.1", "RATE_LIMIT_MAX": "180",
                        "CORS_ORIGINS": "", "PYTHONIOENCODING": "utf-8"})
    # 嵌入模型已在本地缓存时走离线模式:否则每次初始化都要重试连不上的 huggingface.co,
    # 首个请求会被 DNS 重试拖住几十秒(生产网络到 huggingface.co 不可达)。
    cache_root = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface" / "hub"))
    if (cache_root / "models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2").is_dir():
        environment["HF_HUB_OFFLINE"] = "1"
        environment["TRANSFORMERS_OFFLINE"] = "1"
    return environment


def spawn(command: list[str], log_path: Path, *, cwd: Path, env: dict | None = None,
          detached: bool = False) -> subprocess.Popen:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    if detached and os.name == "nt":
        flags |= subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    with log_path.open("ab") as log:
        return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, creationflags=flags,
                                start_new_session=(os.name != "nt" and detached))


def start() -> dict:
    old = read_json(STATE)
    if identity_matches(old.get("supervisor", {})):
        return old
    if port_open():
        raise RuntimeError("Port 8001 belongs to an unmanaged process; nothing was stopped.")
    if not read_json(PREPARED):
        prepare()
    run_id = uuid.uuid4().hex
    process = spawn([str(PYTHON), str(Path(__file__).resolve()), "run", "--run-id", run_id],
                    RUNTIME / "supervisor.log", cwd=ROOT, detached=True)
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Public supervisor stopped; inspect .public-run/supervisor.log.")
        record = read_json(STATE)
        if record.get("run_id") == run_id and record.get("status") in ("running", "starting"):
            return record
        time.sleep(0.2)
    raise RuntimeError("Supervisor did not publish its state; inspect .public-run/supervisor.log.")


def stop() -> dict:
    record = read_json(STATE)
    if not identity_matches(record.get("supervisor", {})):
        # Do not terminate children solely by stale PID records.
        return {"status": "not_running", "message": "No owned live supervisor was signalled."}
    write_json(STOP, {"run_id": record["run_id"]})
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if not identity_matches(record["supervisor"]):
            return read_json(STATE)
        time.sleep(0.3)
    raise RuntimeError("Stop is pending; no unrelated process was killed. Inspect supervisor.log.")


def _verified_app_restart_count(record: dict) -> int:
    """Missing/coerced counters are uncertainty, never unused allowance."""
    counters = record.get('restarts') if isinstance(record, dict) else None
    value = counters.get('server') if isinstance(counters, dict) else None
    if type(value) is not int or value < 0:
        raise PublicStateUnavailable()
    return value


def restart_app(timeout_seconds: float = 150) -> dict:
    """Restart this supervisor's app, retaining its tunnel and current public URL."""
    if not 0 < timeout_seconds <= 600:
        raise RuntimeError("App restart wait must be greater than 0 and at most 600 seconds.")
    record = read_json(STATE)
    restart_count = _verified_app_restart_count(record)
    identities = {name: record.get(name, {}) for name in ("supervisor", "server", "tunnel")}
    if not record.get("run_id") or not all(_valid_identity(value) for value in identities.values()):
        raise RuntimeError("No complete owned public runtime state; nothing was stopped.")
    if len({value["pid"] for value in identities.values()}) != 3:
        raise RuntimeError("Public child identities overlap; nothing was stopped.")
    if record.get("status") != "running" or not record.get("public_url"):
        raise RuntimeError("Public tunnel is not running; app-only restart was not attempted.")
    if read_json(STOP).get("run_id") == record["run_id"]:
        raise RuntimeError("The public supervisor is stopping; nothing was stopped.")
    if restart_count >= 3:
        raise RuntimeError("Supervisor app restart allowance is exhausted; nothing was stopped.")
    if not identity_matches(identities["supervisor"]) or not identity_matches(identities["tunnel"]):
        raise RuntimeError("Owned supervisor or tunnel identity changed; nothing was stopped.")
    latest = read_json(STATE)
    latest_restart_count = _verified_app_restart_count(latest)
    if (latest_restart_count != restart_count
            or latest.get("run_id") != record["run_id"]
            or any(latest.get(name) != identity for name, identity in identities.items())
            or latest.get("public_url") != record["public_url"]):
        raise RuntimeError("Public runtime state changed; nothing was stopped.")
    stop_owned_app(identities["server"])
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        state = read_json(STATE)
        if (state.get("run_id") != record["run_id"]
                or state.get("supervisor") != identities["supervisor"]
                or not identity_matches(identities["supervisor"])):
            raise RuntimeError("Original supervisor stopped or changed; no additional app was started.")
        if (state.get("tunnel") != identities["tunnel"]
                or not identity_matches(identities["tunnel"])
                or state.get("public_url") != record["public_url"]):
            raise RuntimeError("Original tunnel changed during app restart; inspect public runtime status.")
        server = state.get("server", {})
        if (_valid_identity(server) and server != identities["server"]
                and server["pid"] not in (identities["supervisor"]["pid"], identities["tunnel"]["pid"])
                and identity_matches(server) and ready()):
            return {"status": "app_restarted", "run_id": record["run_id"],
                    "public_url": record["public_url"], "local_ready": True,
                    "supervisor": identities["supervisor"], "tunnel": identities["tunnel"],
                    "previous_server": identities["server"], "server": server}
        time.sleep(0.3)
    raise RuntimeError("App restart readiness timed out; no additional instance was started. Inspect app log.")


def stop_child(child: subprocess.Popen | None) -> None:
    if child is not None and child.poll() is None:
        command = child.args if isinstance(child.args, (list, tuple)) else ()
        if (os.name == "nt" and command
                and str(Path(command[0]).resolve()).lower() == str(PYTHON.resolve()).lower()):
            identity = process_identity(child.pid)
            if not _valid_identity(identity):
                raise RuntimeError("Owned app identity is unavailable; refusing an unsafe launcher-only stop.")
            stop_owned_app(identity, require_listener=False)
            child.wait(timeout=8)
            return
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)


def run_cmd(command: list[str]) -> str:
    """Run a short-lived command, returning its stdout or raising on failure."""
    proc = subprocess.run(command, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2000:]
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(command)}\n{tail}")
    return proc.stdout


def _home_cloudflared() -> Path:
    return Path.home() / ".cloudflared"


def named_tunnel_command(network: dict) -> list[str]:
    """Cloudflare named-tunnel command line (fixed hostname, no per-deploy URL)."""
    tunnel = network.get("tunnel_uuid", "") or network.get("tunnel_name", "")
    hostname = network.get("hostname", "")
    if not tunnel or not hostname:
        raise RuntimeError("network.json needs tunnel_uuid/tunnel_name and hostname for mode=named.")
    protocol = network.get("protocol", "auto")
    if protocol not in ("http2", "quic", "auto"):
        raise RuntimeError("Invalid tunnel protocol in .public-run/network.json.")
    if not TUNNEL_CONFIG.is_file():
        raise RuntimeError(
            "Missing .public-run/cloudflared-config.yml; run "
            "'python scripts/public_server.py tunnel-setup --name ... --hostname ...'.")
    # Global flags must precede the `tunnel run` subcommand; `run` takes exactly one arg (the tunnel id).
    return [str(CLOUDFLARED), "--config", str(TUNNEL_CONFIG), "--no-autoupdate",
            "--protocol", protocol, "--edge-ip-version", "4",
            "--metrics", "127.0.0.1:20249", "--loglevel", "info",
            "tunnel", "run", tunnel]


def setup_named_tunnel(name: str, hostname: str) -> dict:
    """One-time named-tunnel provisioning (login must already be done).

    Writes .public-run/cloudflared-config.yml and flips network.json to mode=named.
    The domain's DNS must already be active on Cloudflare for `route dns` to succeed.
    """
    read_json(STATE)
    if not name or not hostname:
        raise RuntimeError("tunnel-setup needs --name and --hostname (e.g. greenagent / greenagent.top).")
    home_cf = _home_cloudflared()
    if not (home_cf / "cert.pem").is_file():
        raise RuntimeError(
            f"Cloudflare login certificate missing ({home_cf / 'cert.pem'}). "
            "Run `cloudflared tunnel login` first.")
    network = read_json(RUNTIME / "network.json")
    uuid = network.get("tunnel_uuid")
    if not uuid:
        creds_before = {p.stem for p in home_cf.glob("*.json")}
        try:
            run_cmd([str(CLOUDFLARED), "tunnel", "create", name])
        except RuntimeError:
            # Name may already exist from a manual run; reuse existing credentials.
            pass
        creds = sorted(home_cf.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        new = [p for p in creds if p.stem not in creds_before]
        uuid = new[0].stem if new else (creds[0].stem if creds else None)
        if not uuid:
            raise RuntimeError("cloudflared tunnel create produced no credentials JSON.")
    creds_file = home_cf / f"{uuid}.json"
    if not creds_file.is_file():
        raise RuntimeError(f"Tunnel credentials missing: {creds_file}")
    config = (
        f"tunnel: {uuid}\n"
        f"credentials-file: {creds_file.as_posix()}\n"
        f"ingress:\n"
        f"  - hostname: {hostname}\n"
        f"    service: http://localhost:{PORT}\n"
        f"  - service: http_status:404\n"
    )
    TUNNEL_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    TUNNEL_CONFIG.write_text(config, encoding="utf-8")
    run_cmd([str(CLOUDFLARED), "tunnel", "route", "dns", name, hostname])
    network.update({"mode": "named", "tunnel_name": name, "tunnel_uuid": uuid,
                    "hostname": hostname})
    write_json(RUNTIME / "network.json", network)
    return {"mode": "named", "tunnel_name": name, "tunnel_uuid": uuid,
            "hostname": hostname, "public_url": f"https://{hostname}"}


def record_app_exit(state: dict, child, *, exit_code: int | None,
                    phase: str, launch_attempt: int) -> None:
    """Record observation, not a crash diagnosis or the cause of termination."""
    observation = {
        "event": "app_exit_observation", "run_id": state["run_id"],
        "pid": child.pid, "launch_attempt": launch_attempt, "phase": phase,
        "reason": "startup_not_ready" if exit_code is None else "observed_exit",
        "observed_at": utc_now(), "exit_code": exit_code,
        "exit_code_hex": (f"0x{exit_code & 0xffffffff:08X}" if os.name == "nt"
                          and exit_code is not None and -(2**31) <= exit_code < 2**32 else None),
        "stop_requested": exit_code is None,
    }
    state["last_app_exit"] = observation
    write_json(STATE, state)
    try:
        print(json.dumps(observation, ensure_ascii=False), flush=True)
    except OSError:
        # State remains the authoritative latest record if stdout is unavailable.
        pass


def run(run_id: str) -> None:
    read_json(STATE)
    record = read_json(PREPARED)
    release = Path(record["release"]).resolve()
    if release.parent != (RUNTIME / "releases").resolve() or not (release / "src/main.py").is_file():
        raise RuntimeError("Prepared release is outside this checkout's public runtime.")
    if port_open():
        raise RuntimeError("Port 8001 is occupied; refusing to replace its process.")
    network = read_json(RUNTIME / "network.json")
    tunnel_mode = network.get("mode", "quick")
    state = dict(record, run_id=run_id, supervisor=process_identity(os.getpid()),
                 status="starting", public_url=None, started_at=utc_now(),
                 chat_transport="polling",
                 mode="named_tunnel" if tunnel_mode == "named" else "quick_tunnel")
    write_json(STATE, state)
    server = tunnel = None
    app_exit_recorded = False
    tunnel_log = RUNTIME / f"tunnel-{run_id}-0.log"
    app_log = RUNTIME / f"app-{run_id}.log"
    restarts = {"server": 0, "tunnel": 0}
    watchdog = TunnelWatchdog()
    try:
        while read_json(STOP).get("run_id") != run_id:
            exit_code = server.poll() if server is not None else None
            if server is None or exit_code is not None:
                if server is not None:
                    if not app_exit_recorded:
                        record_app_exit(state, server, exit_code=exit_code, phase="runtime",
                                        launch_attempt=restarts["server"] + 1)
                    restarts["server"] += 1
                    if restarts["server"] > 3:
                        raise RuntimeError("App failed repeatedly; inspect app log before restarting.")
                if port_open():
                    raise RuntimeError("An unmanaged process acquired 8001; refusing to replace it.")
                server = spawn([str(PYTHON), str(release / "src/main.py"), "--host", "127.0.0.1",
                                "--port", str(PORT)], app_log, cwd=release,
                               env=child_environment())
                app_exit_recorded = False
                state.update(server=process_identity(server.pid), app_log=str(app_log), status="starting")
                write_json(STATE, state)
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline and server.poll() is None and not ready():
                    if read_json(STOP).get("run_id") == run_id:
                        return
                    time.sleep(1)
                if not ready():
                    record_app_exit(state, server, exit_code=server.poll(), phase="startup",
                                    launch_attempt=restarts["server"] + 1)
                    app_exit_recorded = True
                    stop_child(server)
                    time.sleep(2)
                    continue
            if tunnel is None and watchdog.can_start(time.monotonic()):
                tunnel_log = RUNTIME / f"tunnel-{run_id}-{restarts['tunnel']}.log"
                if tunnel_mode == "named":
                    tunnel = spawn(named_tunnel_command(network), tunnel_log, cwd=RUNTIME)
                else:
                    protocol = network.get("protocol", "auto")
                    if protocol not in ("http2", "quic", "auto"):
                        raise RuntimeError("Invalid tunnel protocol in .public-run/network.json.")
                    # Auto chooses QUIC, with HTTP/2 as the alternative transport.
                    # Cloudflared management diagnostics remain loopback-only.
                    tunnel = spawn([str(CLOUDFLARED), "tunnel", "--url", f"http://127.0.0.1:{PORT}",
                                    "--protocol", protocol, "--edge-ip-version", "4",
                                    "--no-autoupdate", "--metrics", "127.0.0.1:20249",
                                    "--loglevel", "info"], tunnel_log, cwd=RUNTIME)
                state.update(tunnel=process_identity(tunnel.pid), tunnel_log=str(tunnel_log),
                             public_url=None, status="connecting")
                watchdog.started(time.monotonic())
                write_json(STATE, state)
            alive = tunnel is not None and tunnel.poll() is None
            connected = alive and edge_ready()
            now = time.monotonic()
            reason = watchdog.failure_reason(now, connected=connected, alive=alive) if tunnel else None
            if reason:
                # Stop only this supervisor's Popen tunnel; the healthy app stays running.
                stop_child(tunnel)
                tunnel = None
                restarts["tunnel"] += 1
                watchdog.failed(time.monotonic(), reason)
                state["tunnel"] = None
                connected = False
                print(f"[public] Tunnel recovery: {reason}; retry in "
                      f"{watchdog.retry_at - time.monotonic():.0f}s", flush=True)
            text = (tunnel_log.read_text(encoding="utf-8", errors="replace")[-150000:]
                    if tunnel_log.exists() else "")
            if tunnel_mode == "named":
                hostname = network.get("hostname", "")
                addresses = [f"https://{hostname}"] if hostname else []
            else:
                addresses = re.findall(r"https://[a-z0-9-]+\.trycloudflare\.com", text)
            state["candidate_url"] = addresses[-1] if addresses else None
            # A printed URL alone is not proof of an established edge connection.
            state["public_url"] = state["candidate_url"] if connected else None
            state["status"] = "running" if connected and state.get("public_url") else "connecting"
            state["tunnel_recovery"] = {
                "last_failure": watchdog.last_failure,
                "consecutive_failures": watchdog.consecutive_failures,
                "retry_after_seconds": round(max(0, watchdog.retry_at - time.monotonic()), 1),
            }
            (RUNTIME / "public-url.txt").write_text(
                state["public_url"] + "/\n" if state["public_url"] else "Tunnel is not connected yet.\n",
                encoding="utf-8")
            state.update(updated_at=utc_now(), restarts=restarts)
            write_json(STATE, state)
            time.sleep(2)
    except Exception as exc:
        state.update(status="failed", error=str(exc))
        print(f"[public] {exc}", flush=True)
    finally:
        cleanup_errors = []
        for name, child in (("tunnel", tunnel), ("server", server)):
            try:
                stop_child(child)
            except Exception as exc:
                cleanup_errors.append(f"{name}: {type(exc).__name__}: {exc}")
        if cleanup_errors:
            state["cleanup_errors"] = cleanup_errors
            print("[public] Runtime cleanup failed: " + "; ".join(cleanup_errors), flush=True)
        state.update(stopped_at=utc_now(), status="failed" if cleanup_errors or state.get("status") == "failed" else "stopped",
                     public_url=None)
        write_json(STATE, state)
        (RUNTIME / "public-url.txt").write_text("Public tunnel is stopped.\n", encoding="utf-8")


def status() -> dict:
    try:
        state = read_json(STATE)
    except PublicStateUnavailable:
        return {"status": "state_unavailable", "state_error": PublicStateUnavailable.code,
                "supervisor_alive": None, "local_ready": None, "public_url": None}
    if not state:
        return {"status": "not_prepared"}
    alive = identity_matches(state.get("supervisor", {}))
    state["supervisor_alive"] = alive
    if not alive:
        state["status"] = "stopped" if state.get("status") != "failed" else "failed"
        state["public_url"] = None
    state["local_ready"] = ready() if alive else False
    return state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "start", "status", "stop", "restart-app", "deploy", "run", "tunnel-setup"))
    parser.add_argument("--run-id", default="")
    parser.add_argument("--ready-timeout", type=float, default=150)
    parser.add_argument("--name", default="")
    parser.add_argument("--hostname", default="")
    args = parser.parse_args()
    try:
        if args.action == "run":
            run(args.run_id or uuid.uuid4().hex)
            return 0
        if args.action == "prepare":
            result = prepare()
        elif args.action == "start":
            result = start()
        elif args.action == "status":
            result = status()
        elif args.action == "stop":
            result = stop()
        elif args.action == "restart-app":
            result = restart_app(args.ready_timeout)
        elif args.action == "tunnel-setup":
            result = setup_named_tunnel(args.name, args.hostname)
        else:
            stop()
            prepare()
            result = start()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("status") == "state_unavailable" else 0
    except Exception as exc:
        print(f"Public entry: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
