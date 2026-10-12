"""Migrate rdkzqd while retaining the current HTTPS tunnel (Windows only).

Preview is the default. Apply uses an independent watchdog armed before pausing
the owned supervisor. Only the verified app launcher/backend are stopped; the
development instance and tunnel are untouched. No credentials enter subprocess
arguments, diagnostics or lease files.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import public_server as public
from migrate_account import migrate_account

ROOT = public.ROOT
MIGRATIONS = public.RUNTIME / "migrations"
QUERY_SYNCHRONIZE = 0x1000 | 0x100000
SUSPEND_RESUME = 0x0800
TERMINATE = 0x0001


def ntdll():
    from ctypes import wintypes
    library = ctypes.WinDLL("ntdll", use_last_error=True)
    library.NtSuspendProcess.argtypes = (wintypes.HANDLE,)
    library.NtSuspendProcess.restype = ctypes.c_long
    library.NtResumeProcess.argtypes = (wintypes.HANDLE,)
    library.NtResumeProcess.restype = ctypes.c_long
    return library


class ProcessGuard:
    """Pin an OS process object and verify creation time/image through that handle."""
    def __init__(self, identity, *, access):
        if os.name != "nt" or not public._valid_identity(identity):
            raise RuntimeError("A complete Windows process identity is required.")
        self.identity = identity
        self.kernel = public._windows_kernel()
        self.handle = self.kernel.OpenProcess(access | QUERY_SYNCHRONIZE, False, identity["pid"])
        if not self.handle:
            raise RuntimeError("The recorded process is unavailable; no maintenance was started.")
        if public._windows_handle_identity(self.kernel, self.handle, identity["pid"]) != identity:
            self.close()
            raise RuntimeError("The recorded process identity changed; no maintenance was started.")

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def alive(self):
        return self.kernel.WaitForSingleObject(self.handle, 0) == 0x102

    def stop(self):
        if self.alive():
            if not self.kernel.TerminateProcess(self.handle, 1):
                raise RuntimeError("Timed-out migration could not be stopped; supervisor remains paused.")
            if self.kernel.WaitForSingleObject(self.handle, 8000) != 0:
                raise RuntimeError("Timed-out migration has not exited; supervisor remains paused.")


@contextmanager
def lease_mutex(lease_id):
    """Serialize normal/emergency resume, including abandoned-owner recovery."""
    from ctypes import wintypes
    kernel = public._windows_kernel()
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    kernel.ReleaseMutex.restype = wintypes.BOOL
    handle = kernel.CreateMutexW(None, False, "Local\\GreenAgentMigration-" + lease_id)
    if not handle:
        raise RuntimeError("Maintenance coordination mutex is unavailable.")
    acquired = False
    try:
        wait = kernel.WaitForSingleObject(handle, 10000)
        if wait not in (0, 0x80):
            raise RuntimeError("Maintenance coordination mutex timed out.")
        acquired = True
        yield
    finally:
        if acquired:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def lease_path(path):
    path = Path(path).resolve()
    if path.parent != MIGRATIONS.resolve() or not path.name.startswith("live-") or path.suffix != ".json":
        raise RuntimeError("Maintenance lease must be inside this runtime's migration directory.")
    return path


def load_lease(path):
    value = public.read_json(lease_path(path))
    if not value or not isinstance(value.get("lease_id"), str) or not value["lease_id"].isalnum():
        raise RuntimeError("Maintenance lease is missing or invalid.")
    return value


def restore_once(path, guard, reason):
    """Exactly one coordinator resumes the same guarded supervisor object."""
    record = load_lease(path)
    with lease_mutex(record["lease_id"]):
        latest = load_lease(path)
        if latest["lease_id"] != record["lease_id"] or latest.get("supervisor") != guard.identity:
            raise RuntimeError("Maintenance lease ownership changed; refusing an unrelated resume.")
        if latest.get("phase") in ("resumed", "cancelled"):
            return False
        if not guard.alive():
            raise RuntimeError("Original supervisor exited; there is no owned process to resume.")
        if ntdll().NtResumeProcess(guard.handle) < 0:
            raise RuntimeError("Original supervisor could not be resumed; watchdog recovery remains armed.")
        latest.update(phase="resumed", restored_by=reason, restored_at=public.utc_now())
        public.write_json(path, latest)
        return True


def watchdog(path, timeout):
    """Recover from wrapper exit/crash or kill a timed-out wrapper before resuming."""
    path = lease_path(path)
    initial = load_lease(path)
    with ProcessGuard(initial["supervisor"], access=SUSPEND_RESUME) as supervisor:
        with ProcessGuard(initial["owner"], access=TERMINATE) as owner:
            with lease_mutex(initial["lease_id"]):
                current = load_lease(path)
                if current["lease_id"] != initial["lease_id"] or current.get("phase") != "arming":
                    raise RuntimeError("Maintenance lease was not armed by its owner.")
                current.update(phase="armed", watchdog=public.process_identity(os.getpid()))
                public.write_json(path, current)
            try:
                deadline = time.monotonic() + timeout
                while True:
                    current = load_lease(path)
                    if current.get("phase") in ("resumed", "cancelled"):
                        return {"status": "watchdog_finished"}
                    if not owner.alive():
                        restore_once(path, supervisor, "watchdog_owner_exit")
                        return {"status": "supervisor_recovered"}
                    if time.monotonic() >= deadline:
                        # Never resume while a live migration can still write databases.
                        owner.stop()
                        restore_once(path, supervisor, "watchdog_timeout")
                        return {"status": "supervisor_recovered_after_timeout"}
                    time.sleep(0.25)
            except BaseException:
                # A diagnostic or coordination failure must not abandon a pause.
                # Pinning and stopping the owner precedes any emergency resume.
                owner.stop()
                with lease_mutex(initial["lease_id"]):
                    latest = public.read_json(path)
                    if latest.get("phase") not in ("resumed", "cancelled") and supervisor.alive():
                        if ntdll().NtResumeProcess(supervisor.handle) < 0:
                            raise RuntimeError("Emergency supervisor resume failed; inspect watchdog log.") from None
                        recovered = {**initial, "phase": "resumed", "restored_by": "watchdog_error"}
                        try:
                            public.write_json(path, recovered)
                        except OSError:
                            pass  # The owned supervisor was resumed even if the disk is full.
                raise


def wait_watchdog(path, process, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        lease = load_lease(path)
        if lease.get("phase") == "armed" and public.identity_matches(lease.get("watchdog", {})):
            return
        if process.poll() is not None:
            raise RuntimeError("Maintenance watchdog stopped before it was armed; nothing was paused.")
        time.sleep(0.15)
    raise RuntimeError("Maintenance watchdog did not arm; nothing was paused.")


def wait_replacement(record, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = public.read_json(public.STATE)
        if (current.get("run_id") != record["run_id"]
                or current.get("supervisor") != record["supervisor"]
                or not public.identity_matches(record["supervisor"])):
            raise RuntimeError("Original public supervisor changed; no additional instance was started.")
        if current.get("tunnel") != record["tunnel"] or not public.identity_matches(record["tunnel"]):
            raise RuntimeError("Original HTTPS tunnel changed; inspect public runtime status.")
        server = current.get("server", {})
        if (server != record["server"] and public._valid_identity(server)
                and public.identity_matches(server) and public.ready()
                and current.get("public_url") == record["public_url"]):
            return current
        time.sleep(0.3)
    raise RuntimeError("Public app readiness timed out; no additional instance was started.")


def migrate_live(*, apply=False, maintenance_timeout=180, ready_timeout=150):
    options = {"apply": apply, "source_env": ROOT / ".env", "target_env": public.PROD_ENV,
               "backup_root": MIGRATIONS}
    if not apply:
        return migrate_account(ROOT / "data-dev", public.PROD_DATA, "rdkzqd", **options)
    if os.name != "nt" or not 30 <= maintenance_timeout <= 600 or not 1 <= ready_timeout <= 600:
        raise RuntimeError("Live apply requires Windows and bounded maintenance/readiness timeouts.")
    # Fail missing identities, ownership conflicts or decrypt errors before any pause.
    migrate_account(ROOT / "data-dev", public.PROD_DATA, "rdkzqd", **{**options, "apply": False})
    record = public.read_json(public.STATE)
    identities = [record.get(name, {}) for name in ("supervisor", "server", "tunnel")]
    if (record.get("status") != "running" or not record.get("run_id") or not record.get("public_url")
            or not all(public._valid_identity(value) for value in identities)
            or len({value["pid"] for value in identities}) != 3
            or public.read_json(public.STOP).get("run_id") == record["run_id"]
            or int(record.get("restarts", {}).get("server", 0)) >= 3
            or not public.identity_matches(record["tunnel"]) or not public.ready()):
        raise RuntimeError("No ready owned public runtime with restart capacity; nothing was paused.")
    if Path(record.get("data_dir", "")).resolve() != public.PROD_DATA.resolve() or record.get("port") != public.PORT:
        raise RuntimeError("Public runtime data/port differs from the selected production environment.")
    owner = public.process_identity(os.getpid())
    if not public._valid_identity(owner) or owner["pid"] in {value["pid"] for value in identities}:
        raise RuntimeError("Maintenance owner identity is unsafe; nothing was paused.")
    MIGRATIONS.mkdir(parents=True, exist_ok=True)
    lease_id = uuid.uuid4().hex
    path = MIGRATIONS / ("live-" + lease_id + ".json")
    lease = {"lease_id": lease_id, "phase": "arming", "owner": owner,
             "supervisor": record["supervisor"], "run_id": record["run_id"],
             "created_at": public.utc_now()}
    public.write_json(path, lease)
    app_stopped = False
    pause_attempted = False
    result = None
    failure = None
    with ProcessGuard(record["supervisor"], access=SUSPEND_RESUME) as supervisor:
        try:
            watcher = public.spawn([sys.executable, str(Path(__file__).resolve()), "--watchdog", str(path),
                                    "--maintenance-timeout", str(maintenance_timeout)],
                                   MIGRATIONS / ("watchdog-" + lease_id + ".log"), cwd=ROOT, detached=True)
            wait_watchdog(path, watcher)
            with lease_mutex(lease_id):
                current = public.read_json(public.STATE)
                if (current.get("run_id") != record["run_id"]
                        or any(current.get(name) != record[name] for name in ("supervisor", "server", "tunnel"))):
                    raise RuntimeError("Public runtime changed before maintenance; nothing was paused.")
                pause_attempted = True
                if ntdll().NtSuspendProcess(supervisor.handle) < 0:
                    raise RuntimeError("Public supervisor could not be paused; migration was not started.")
                paused = load_lease(path)
                paused.update(phase="paused", paused_at=public.utc_now())
                public.write_json(path, paused)
            # Re-read after suspend: the supervisor cannot race app creation now.
            stable = public.read_json(public.STATE)
            if stable.get("server") != record["server"] or stable.get("run_id") != record["run_id"]:
                raise RuntimeError("App identity changed at maintenance boundary; migration was not started.")
            public.stop_owned_app(record["server"])
            app_stopped = True
            if public.port_open():
                raise RuntimeError("Production port remains occupied; migration was not started.")
            result = migrate_account(ROOT / "data-dev", public.PROD_DATA, "rdkzqd", **options)
        except Exception as error:
            failure = error
        finally:
            if pause_attempted:
                restore_once(path, supervisor, "wrapper_finally")
            else:
                with lease_mutex(lease_id):
                    cancelled = load_lease(path)
                    cancelled.update(phase="cancelled")
                    public.write_json(path, cancelled)
    needs_ready_wait = app_stopped or (pause_attempted and (
        not public.identity_matches(record["server"]) or not public.ready()))
    if needs_ready_wait:
        restored = wait_replacement(record, ready_timeout)
        if result is not None:
            result.update(public_url=restored["public_url"], local_ready=True,
                          tunnel_preserved=True, supervisor_preserved=True, maintenance_lease=str(path))
    if failure:
        raise failure
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--watchdog", type=Path)
    parser.add_argument("--maintenance-timeout", type=float, default=180)
    parser.add_argument("--ready-timeout", type=float, default=150)
    args = parser.parse_args()
    try:
        if args.watchdog:
            if not 30 <= args.maintenance_timeout <= 600:
                raise RuntimeError("Watchdog timeout must be between 30 and 600 seconds.")
            result = watchdog(args.watchdog, args.maintenance_timeout)
        else:
            result = migrate_live(apply=args.apply, maintenance_timeout=args.maintenance_timeout,
                                  ready_timeout=args.ready_timeout)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as error:
        print(json.dumps({"status": "failed", "error": str(error)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
