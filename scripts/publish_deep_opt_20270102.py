"""Scoped Managed Release for Deep Optimization (2027-01-02): 27 bounded runtime/web/config files."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release
import publish_m0_m5_final_20270102 as previous

BASE = "20270102-065827-9b8650"
SHA = "bcdef48c47eec33f51e040c5d16e1e5461f012d598ccd5b86a8d0f8302388fed"
WORK = release.ROOT / ".dev-run/deep-opt-20270102"

FILES = [
    "config/mcp_servers.yaml",
    "scripts/mcp_green_domain_server.py",
    "src/agent/core.py",
    "src/agent/energy/handler.py",
    "src/agent/energy/intake.py",
    "src/agent/energy/ipmvp_baseline.py",
    "src/agent/energy/lcc_and_pv_scheduler.py",
    "src/agent/energy/meter_and_ha_adapter.py",
    "src/agent/energy/planner.py",
    "src/agent/energy/policies.py",
    "src/agent/sandbox_runtime.py",
    "src/agent/tools/energy_bill_compare.py",
    "src/agent/tools/extended.py",
    "src/agent/travel/multimodal_optimizer.py",
    "src/agent/travel/plan_check.py",
    "src/mcp/streamable_client.py",
    "src/server/health.py",
    "src/user_profile/domain_mining.py",
    "src/utils/egress_guard.py",
    "src/utils/sandbox.py",
    "src/utils/sandbox_docker.py",
    "web/chat-composer-v2.js",
    "web/codex-ui.css",
    "web/energy-card.js",
    "web/index.html",
    "web/stream-client.js",
    "web/travel-map.js",
]


def original():
    old, source, files = gate.verified_base(release.POINTER)
    release.check(
        len(set(FILES)) == 27 and set(FILES) <= set(files),
        f"scope drift: {len(set(FILES))} files, missing={sorted(set(FILES) - set(files))}",
    )
    return old, source, files


if __name__ == "__main__":
    gate.BASE, gate.SHA, gate.WORK = BASE, SHA, WORK
    previous.WORK = WORK
    release.BASE, release.WORK, release.FILES, release.original = BASE, WORK, FILES, original
    action = sys.argv[1]
    actions = {
        "build": release.build,
        "preflight": lambda: release.preflight()[0],
        "apply": release.apply,
        "verify": previous.verify,
        "rollback": gate.rollback,
    }
    result = actions[action]()
    if action == "verify":
        failed = [url for url, item in result["checks"].items() if not item["ok"]]
        summary = {k: v for k, v in result.items() if k != "checks"}
        summary["probe_count"] = len(result["checks"])
        summary["failed_probes"] = failed
        print(json.dumps(summary, ensure_ascii=False))
        sys.exit(0 if result["all_ok"] else 1)
    print(json.dumps(result, ensure_ascii=False))
