"""Scoped Managed Release for Full-Site Live Wiring Fixes (2027-01-02): 6 bounded runtime/web files."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release
import publish_m0_m5_final_20270102 as previous

BASE = "20270102-082559-41c6ff"
SHA = "7440c8eda70c4d19891e46a06e301f9852caf9238c557e4ed200008c339189d1"
WORK = release.ROOT / ".dev-run/live-wiring-release-20270102"

FILES = [
    "src/server/routers/system.py",
    "web/skills.js",
    "web/beta-features.js",
    "web/chat-composer-v2.js",
    "web/pm-theory-ux.js",
    "web/index.html",
]


def original():
    old, source, files = gate.verified_base(release.POINTER)
    release.check(len(set(FILES)) == 6 and set(FILES) <= set(files), f"scope drift: {len(set(FILES))}")
    return old, source, files


def verify():
    base_res = previous.verify()
    record = release.read(release.POINTER)
    root = Path(record["release"])
    extra_checks = {}
    observed_models = {}
    for host in ["http://127.0.0.1:8001", "https://greenagent.top"]:
        extra_cases = [
            ("/api/models", 200, None),
            ("/api/health", 200, None),
            ("/pack-tree.css", 200, (root / "web/pack-tree.css").read_bytes()),
            ("/pack-tree.js", 200, (root / "web/pack-tree.js").read_bytes()),
            ("/pm-theory-ux.js?v=20270102.1", 200, (root / "web/pm-theory-ux.js").read_bytes()),
            ("/behavior.js?v=20270102.1", 200, (root / "web/behavior.js").read_bytes()),
            ("/beta-features.js", 200, (root / "web/beta-features.js").read_bytes()),
            ("/api/behavior/growth-summary", 401, None),
            ("/api/energy/bill-verify", 401, None),
            ("/#growth-open-btn-check", 200, None),
        ]
        for path, expected_status, expected_body in extra_cases:
            req_path = "/" if path == "/#growth-open-btn-check" else path
            cmd = ["curl.exe", "-sS", "--max-time", "25", "-w", "%{http_code}"]
            if req_path.endswith("bill-verify"):
                cmd += ["-H", "Content-Type: application/json", "-d", "{}"]
            r = subprocess.run(cmd + [host + req_path], capture_output=True, timeout=30)
            code = int(r.stdout[-3:] or 0)
            raw = r.stdout[:-3]
            ok = r.returncode == 0 and code == expected_status
            if expected_body is not None:
                ok = ok and raw == expected_body
            if path == "/api/models":
                try:
                    m = json.loads(raw)
                    ok = ok and m.get("ok") is True and bool(m.get("current"))
                    observed_models[host] = m.get("current")
                except Exception:
                    ok = False
            elif path == "/api/health":
                try:
                    h = json.loads(raw)
                    ok = ok and h.get("ok") is True and h.get("health", {}).get("checks", {}).get("sandbox", {}).get("status") == "ok"
                except Exception:
                    ok = False
            elif path == "/#growth-open-btn-check":
                ok = ok and b'id="growth-open-btn"' in raw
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
        "observed_models": observed_models,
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
