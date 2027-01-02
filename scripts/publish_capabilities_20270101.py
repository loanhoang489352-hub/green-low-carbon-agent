"""Bounded capability release. Build and verify against the previous managed manifest."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release
import publish_opt_fixes_20270101 as previous

BASE = "20270101-162319-524acd"
SHA = "302f2ed6e8c5fa702067e09bb6204c83ea0c4303dd378548388efbae72416155"
WORK = release.ROOT / ".dev-run/capabilities-20270101"
FILES = """
config/mcp_servers.yaml config/mcp_private.yaml
plugins/green_lifestyle.py
scripts/capability_stdio.py scripts/mcp_real_server.py
scripts/mcp_mobility_server.py scripts/mcp_private_server.py scripts/mcp_rail_server.py
scripts/rail_mcp/rail.bundle.mjs scripts/rail_mcp/THIRD_PARTY_NOTICES.txt
skills/carbon-accounting/SKILL.md skills/carbon-accounting/references/factor-boundaries.md
skills/low-carbon-diet-consumption/SKILL.md skills/low-carbon-diet-consumption/references/usage.md
skills/ev-and-smart-home-scheduler/SKILL.md skills/ev-and-smart-home-scheduler/references/usage.md
skills/household-energy-budget/SKILL.md skills/household-energy-budget/references/usage.md
src/agent/cognitive_engine.py src/agent/decision/scorer.py src/agent/routing/router.py
src/agent/skill_router.py src/agent/tool_dispatcher.py src/agent/skills/lifestyle.py
src/agent/tools/bill_and_label_ocr.py src/agent/tools/carbon_inclusive_ledger.py
src/agent/tools/_lifestyle_inputs.py src/agent/tools/diet_consumption_lca.py
src/agent/tools/ev_and_smart_home_scheduler.py src/agent/tools/household_energy_budget.py
src/agent/tools/extended.py src/agent/travel/handler.py src/agent/travel/rail_tickets.py
src/agent/travel/outdoor.py src/agent/travel/plan_check.py src/agent/travel/route_handler.py
src/llm/client.py src/mcp/__init__.py src/server/routers/__init__.py
src/server/routers/bill_ocr.py src/server/routers/private_sync.py src/skill_market/files.py
web/energy.html
""".split()

TESTS = """
test_capability_integration.py test_bill_and_label_ocr.py test_bill_ocr_ui.py
test_lifestyle_capabilities.py test_rail_mcp_20270101.py test_progressive_skills_20270101.py
test_skills_migration_orchestrator_20270101.py test_travel_weather_safety.py
test_wave12_weather_and_scoring_20261227.py test_travel_plan_check_20261130.py
test_mcp_registry.py test_real_mcp_config.py test_carbon_mcp_recommendations.py
""".split()


def original():
    before, source, files = gate.verified_base(release.POINTER)
    release.check(len(files) == 724 and len(FILES) == len(set(FILES)) == 43, "scope drift")
    return before, source, files


def preflight():
    # Another local task edited the catalogue after freezing. Verify just the
    # three approved additions against the immutable base, not that later edit.
    before, source, files = original()
    receipt = release.read(WORK / "candidate.json")
    record = receipt["record"]
    root = Path(record["release"]).resolve()
    release.check(root.parent == source.parent and root.name == record["release_id"] and root != source
                  and record["port"] == before["port"] and record["data_dir"] == before["data_dir"], "bad candidate")
    release.check(release.digest(root / "manifest.json") == receipt["manifest_sha256"] ==
                  "b6666553e2dc4c6caed3697f51db085b4a75c86eccadd63603f965189e6b955b", "manifest drift")
    candidate = release.read(root / "manifest.json")["files"]
    release.check(set(candidate) == set(files) | set(FILES), "scope drift")
    release.check(set(release.gate.files(root)) == set(candidate), "unexpected release file")
    for key, value in candidate.items():
        if key == "src/skill_market/files.py":
            marker = b"_BUILTIN_SKILL_DIRS = {\n"
            additions = b"".join(f"    '{s.replace('-', '_')}': '{s}',\n".encode() for s in (
                "low-carbon-diet-consumption", "ev-and-smart-home-scheduler", "household-energy-budget"))
            base = (source / key).read_bytes()
            release.check(base.count(marker) == 1 and marker + additions in (release.ROOT / key).read_bytes(),
                          "catalogue mappings changed")
            expected = base.replace(marker, marker + additions)
            reference = dict(sha256=hashlib.sha256(expected).hexdigest(), bytes=len(expected))
        else:
            reference = release.info(release.ROOT / key) if key in FILES else files[key]
        release.check(release.info(root / key) == value == reference, "drift " + key)
    return release.check_live(BASE), before, record


def checks():
    candidate = release.read(WORK / "candidate.json")
    root = Path(candidate["record"]["release"])
    release.check(root.parent.resolve() == (release.POINTER.parent / "releases").resolve(), "bad release")
    release.check(release.digest(root / "manifest.json") == candidate["manifest_sha256"], "manifest drift")
    files = release.read(root / "manifest.json")["files"]
    # Run a byte-equivalent copy, never add test scripts or fixture data to the managed release.
    fixture = WORK / ("fixture-" + root.name)
    fixture.mkdir(exist_ok=True)
    for key, info in files.items():
        dest = fixture / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / key, dest)
        release.check(release.info(dest) == info, "fixture drift " + key)
    (fixture / "tests").mkdir(exist_ok=True)
    for name in [*TESTS, "conftest.py"]:
        shutil.copyfile(release.ROOT / "tests" / name, fixture / "tests" / name)
    for name in ("mock_http_mcp_server.py", "mcp_mock_server.py"):
        release.check("scripts/" + name not in files, "test server in production")
        shutil.copyfile(release.ROOT / "scripts" / name, fixture / "scripts" / name)
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "PATH","SYSTEMROOT","APPDATA","LOCALAPPDATA","USERPROFILE","TEMP","TMP","WINDIR",
        "COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","PROGRAMDATA","PATHEXT","HOMEDRIVE","HOMEPATH"}}
    env.update(PYTHONPATH=str(fixture / "src"), PYTHONUTF8="1", DATA_DIR=str(fixture / "data-test"),
               RUN_BROWSER_TESTS="1", CAPABILITY_ROOT=str(fixture), BILL_OCR_RELEASE_ROOT=str(fixture))
    log = WORK / (root.name + "-checks.log")
    with log.open("wb") as out:
        result = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "--tb=short",
                                 "--basetemp", str(fixture / "temp-checks")], cwd=fixture,
                                env=env, stdout=out, stderr=subprocess.STDOUT, timeout=600)
    tail = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    print("\n".join(tail[-25:]))
    release.check(result.returncode == 0 and "passed" in tail[-1] and "skipped" not in tail[-1], "candidate tests failed")
    release.check(all(release.info(fixture / key) == v for key, v in files.items()), "tests altered fixture")
    payload = dict(passed=True, manifest_sha256=candidate["manifest_sha256"],
                   log_sha256=release.digest(log), summary=tail[-1])
    release.save(WORK / "checks.json", payload)
    return payload


def verify():
    previous.WORK = WORK
    result = previous.verify()
    root = Path(release.read(release.POINTER)["release"])
    expected = (root / "web/energy.html").read_text(encoding="utf-8").encode()
    for host in ("http://127.0.0.1:8001", "https://greenagent.top"):
        for path, method, code in (("/energy.html","GET",200), ("/api/energy/private-sync","GET",401),
                                   ("/api/energy/bill-ocr","POST",401), ("/api/energy/private-sync","POST",401),
                                   ("/api/mcp/status","GET",404)):
            cmd = ["curl.exe","-sS","--max-time","20","-w","%{http_code}"]
            if method == "POST":
                cmd += ["-H","Content-Type: application/json","-d","{}"]
            r = subprocess.run(cmd + [host + path],capture_output=True, timeout=25)
            raw, status = r.stdout[:-3], int(r.stdout[-3:] or 0)
            ok = r.returncode == 0 and status == code and (code != 200 or raw == expected)
            result["checks"][method+" "+host+path] = dict(status=status,ok=ok,sha256=hashlib.sha256(raw).hexdigest())
    result["http_ok"] = all(t["ok"] for t in result["checks"].values())
    result["all_ok"] = result["all_ok"] and result["http_ok"]
    release.save(WORK / "capabilities-verification.json",result)
    return dict(all_ok=result["all_ok"], count=len(result["checks"]), restarts=result["restarts"],
                failures=[k for k,v in result["checks"].items() if not v["ok"]])


if __name__ == "__main__":
    gate.BASE, gate.SHA, gate.WORK = BASE, SHA, WORK
    release.BASE, release.WORK, release.FILES, release.original = BASE, WORK, FILES, original
    release.preflight = preflight
    actions = {"build": release.build, "checks": checks, "preflight": lambda: release.preflight()[0],
               "apply": release.apply, "verify": verify, "rollback": gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == "verify" and not result["all_ok"]:
        sys.exit(1)
