"""Start and control this checkout's local Green Agent without touching other processes."""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENTRY_POINT = PROJECT_ROOT / "src" / "main.py"
CONTROL_DIR = PROJECT_ROOT / ".dev-run"
PID_FILE = CONTROL_DIR / "server.json"
LOG_FILE = CONTROL_DIR / "server.log"
READY_TIMEOUT_SECONDS = 30
STOP_TIMEOUT_SECONDS = 15


def _read_dotenv() -> dict[str, str]:
    """Read local settings without printing or otherwise exposing secret values."""
    env_file = PROJECT_ROOT / ".env"
    values: dict[str, str] = {}
    if not env_file.is_file():
        return values
    try:
        from dotenv import dotenv_values

        values = {k: v for k, v in dotenv_values(env_file).items() if k and v is not None}
    except ImportError:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _port() -> int:
    configured = os.environ.get("PORT") or _read_dotenv().get("PORT") or "8000"
    try:
        port = int(configured)
    except ValueError as exc:
        raise ValueError("PORT must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError("PORT must be between 1 and 65535")
    return port


def _read_record() -> dict | None:
    try:
        record = json.loads(PID_FILE.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or not isinstance(record.get("pid"), int):
            return None
        return record
    except (OSError, ValueError, TypeError):
        return None


def _process_alive(pid: int) -> bool:
    if os.name == "nt":
        # A zero-time wait distinguishes an exited process from a reused/stale PID.
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel32.WaitForSingleObject.restype = wintypes.DWORD
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x00000102  # WAIT_TIMEOUT
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _process_command_line(pid: int) -> str | None:
    if os.name == "nt":
        command = (
            f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}'; "
            "if ($p) { $p.CommandLine }"
        )
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return result.stdout.strip() if result.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    cmdline = Path(f"/proc/{pid}/cmdline")
    try:
        return cmdline.read_bytes().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return None


def _process_metadata(pid: int) -> dict | None:
    """Read stable process identity fields when Windows blocks command-line access."""
    if os.name != "nt":
        return None
    command = (
        f"$p=Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
        "if ($p) { [pscustomobject]@{Path=$p.Path; "
        "StartTimeUtc=$p.StartTime.ToUniversalTime().ToString('o')} | ConvertTo-Json -Compress }"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None
        value = json.loads(result.stdout)
        return value if isinstance(value, dict) else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _is_our_process(record: dict) -> bool:
    pid = record["pid"]
    if not _process_alive(pid):
        return False
    command_line = _process_command_line(pid)
    if command_line:
        return str(ENTRY_POINT).casefold() in command_line.casefold()

    # Some managed Windows environments deny Win32_Process.CommandLine access.
    # Fall back only when both executable path and recorded start time match.
    metadata = _process_metadata(pid)
    if not metadata or not metadata.get("Path") or not record.get("started_at"):
        return False
    expected_python = record.get("python")
    if not expected_python:
        venv_python = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
        expected_python = str(venv_python if venv_python.is_file() else Path(sys.executable).resolve())
    if os.path.normcase(metadata["Path"]) != os.path.normcase(expected_python):
        return False
    try:
        expected_start = datetime.fromisoformat(record["started_at"])
        if expected_start.tzinfo is None:
            expected_start = expected_start.astimezone()
        actual_start = datetime.fromisoformat(metadata["StartTimeUtc"].replace("Z", "+00:00"))
        difference = abs((actual_start - expected_start.astimezone(timezone.utc)).total_seconds())
    except (KeyError, TypeError, ValueError):
        return False
    return difference <= 10


def _port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _ready(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/ready", timeout=2) as response:
            return response.status == 200
    except (OSError, URLError, TimeoutError):
        return False


def _remove_record() -> None:
    try:
        PID_FILE.unlink()
    except FileNotFoundError:
        pass


def start() -> int:
    port = _port()
    old = _read_record()
    if old and _process_alive(old["pid"]):
        if _is_our_process(old):
            print(f"Green Agent is already running (PID {old['pid']}, port {old.get('port')}).")
            return 0
        print("Refusing to start: the PID record points to another process; inspect .dev-run/server.json.")
        return 2
    _remove_record()

    if _port_is_open(port):
        print(f"Refusing to start: port {port} is already used by a process this script does not own.")
        return 2

    CONTROL_DIR.mkdir(parents=True, exist_ok=True)
    venv_python = PROJECT_ROOT / ".venv" / "Scripts" / "python.exe"
    python = str(venv_python if venv_python.is_file() else Path(sys.executable).resolve())
    env = os.environ.copy()
    env.update(_read_dotenv())
    env["ENV_FILE"] = str(PROJECT_ROOT / ".env")

    with LOG_FILE.open("ab") as log:
        log.write(f"\n\n===== Codex dev start {datetime.now().isoformat(timespec='seconds')} =====\n".encode())
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
        process = subprocess.Popen(
            [python, str(ENTRY_POINT)],
            cwd=PROJECT_ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
            start_new_session=(os.name != "nt"),
        )

    record = {
        "pid": process.pid,
        "port": port,
        "entry_point": str(ENTRY_POINT),
        "python": python,
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    PID_FILE.write_text(json.dumps(record, indent=2), encoding="utf-8")

    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if not _process_alive(process.pid):
            _remove_record()
            print(f"Startup failed; see {LOG_FILE}.")
            return 1
        if _ready(port):
            print(f"Green Agent is ready at http://127.0.0.1:{port} (PID {process.pid}).")
            print(f"Logs: {LOG_FILE}")
            return 0
        time.sleep(0.5)

    print(f"Process started (PID {process.pid}) but readiness timed out; see {LOG_FILE}.")
    return 1


def status() -> int:
    record = _read_record()
    if not record:
        print("Green Agent is not managed by this script.")
        return 1
    if not _is_our_process(record):
        if not _process_alive(record["pid"]):
            _remove_record()
            print("Green Agent is stopped (removed stale PID record).")
        else:
            print("PID record does not match the Green Agent process; refusing to signal it.")
        return 1
    port = record.get("port", _port())
    ready = _ready(port)
    print(f"Green Agent PID {record['pid']} on port {port}; readiness: {'ready' if ready else 'not ready'}.")
    return 0 if ready else 1


def stop() -> int:
    record = _read_record()
    if not record:
        print("No managed Green Agent PID record; no processes were stopped.")
        return 1
    if not _process_alive(record["pid"]):
        _remove_record()
        print("Green Agent was already stopped (removed stale PID record).")
        return 0
    if not _is_our_process(record):
        print("PID record does not match this checkout's server; refusing to signal it.")
        return 2

    try:
        stop_signal = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM
        os.kill(record["pid"], stop_signal)
    except (OSError, AttributeError) as exc:
        print(f"Could not send a graceful stop signal: {exc}")
        return 2

    deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if not _process_alive(record["pid"]):
            _remove_record()
            print("Green Agent stopped gracefully.")
            return 0
        time.sleep(0.25)

    print(f"Graceful shutdown timed out; process was left running (PID {record['pid']}).")
    print("Inspect the server log before deciding whether to stop it manually.")
    return 1


def logs() -> int:
    if not LOG_FILE.is_file():
        print("No development server log exists yet.")
        return 1
    lines = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    print("\n".join(lines[-100:]))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("start", "stop", "status", "logs"))
    args = parser.parse_args()
    return {"start": start, "stop": stop, "status": status, "logs": logs}[args.command]()


if __name__ == "__main__":
    raise SystemExit(main())
