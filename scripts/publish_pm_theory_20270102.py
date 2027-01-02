"""Scoped Managed Release for PM & Thesis Theory Wiring (2027-01-02): 9 bounded runtime/web files."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release
import publish_m0_m5_final_20270102 as previous

BASE = "20270102-082310-3d092a"
SHA = "41ad25f94da42908db6d1af2424a767cf9b4f8f3fef56829be88b9eaf43b73ee"
WORK = release.ROOT / ".dev-run/pm-theory-20270102"

FILES = [
    "src/server/routers/utility_prefs.py",
    "src/server/routers/bill_ocr.py",
    "src/server/routers/system.py",
    "src/agent/energy/handler.py",
    "web/pm-theory-ux.js",
    "web/energy-card.js",
    "web/behavior.js",
    "web/index.html",
    "web/codex-ui.css",
]


def original():
    old, source, files = gate.verified_base(release.POINTER)
    release.check(len(set(FILES)) == 9, f"scope drift: {len(set(FILES))}")
    return old, source, files


def verify():
    base_res = previous.verify()
    record = release.read(release.POINTER)
    root = Path(record["release"])
    extra_checks = {}
    for host in ["http://127.0.0.1:8001", "https://greenagent.top"]:
        extra_cases = [
            ("/api/health", 200, None),
            ("/pm-theory-ux.js?v=20270102.1", 200, (root / "web/pm-theory-ux.js").read_bytes()),
            ("/behavior.js?v=20270102.1", 200, (root / "web/behavior.js").read_bytes()),
            ("/energy-card.js?v=20270102.1", 200, (root / "web/energy-card.js").read_bytes()),
            ("/codex-ui.css", 200, (root / "web/codex-ui.css").read_bytes()),
            ("/api/behavior/growth-summary", 401, None),
            ("/api/energy/bill-verify", 401, None),
        ]
        for path, expected_status, expected_body in extra_cases:
            cmd = ["curl.exe", "-sS", "--max-time", "25", "-w", "%{http_code}"]
            if path.endswith("bill-verify"):
                cmd += ["-H", "Content-Type: application/json", "-d", "{}"]
            r = subprocess.run(cmd + [host + path], capture_output=True, timeout=30)
            code = int(r.stdout[-3:] or 0)
            raw = r.stdout[:-3]
            ok = r.returncode == 0 and code == expected_status
            if expected_body is not None:
                ok = ok and raw == expected_body
            if path == "/api/health":
                try:
                    h = json.loads(raw)
                    ok = ok and h.get("ok") is True and h.get("health", {}).get("checks", {}).get("sandbox", {}).get("status") == "ok"
                except Exception:
                    ok = False
            extra_checks[host + path] = {
                "status": code,
                "ok": ok,
                "sha256": hashlib.sha256(raw).hexdigest() if raw else None,
            }
    all_checks = {**base_res["checks"], **extra_checks}
    failed = [u for u, c in all_checks.items() if not c["ok"]]
    http_ok = all(c["ok"] for c in all_checks.values())
    out = {
        "release_id": base_res["release_id"],
        "status": base_res["status"],
        "local_ready": base_res["local_ready"],
        "restarts": base_res["restarts"],
        "no_startup_traceback": base_res["no_startup_traceback"],
        "http_ok": http_ok,
        "all_ok": bool(base_res["all_ok"] and http_ok),
        "probe_count": len(all_checks),
        "passed_count": len(all_checks) - len(failed),
        "failed_probes": failed,
        "live_packs": base_res["live_packs"],
        "atomic_skills": base_res["atomic_skills"],
    }
    release.save(WORK / "verification-full.json", out)
    return out


if __name__ == "__main__":
    gate.BASE, gate.SHA, gate.WORK = BASE, SHA, WORK
    previous.WORK = WORK
    release.BASE, release.WORK, release.FILES, release.original = BASE, WORK, FILES, original
    action = sys.argv[1]
    actions = {
        "build": release.build,
        "preflight": lambda: release.preflight()[0],
        "apply": release.apply,
        "verify": verify,
        "rollback": gate.rollback,
    }
    result = actions[action]()
    print(json.dumps(result, ensure_ascii=False))
    if action == "verify" and not result["all_ok"]:
        sys.exit(1)
