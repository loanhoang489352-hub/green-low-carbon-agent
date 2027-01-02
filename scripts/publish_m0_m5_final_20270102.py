"""H03 Scoped Managed Release for M0-M5 Full Delivery, Sandbox P0/P1, 27 Atomic Skills & 8/8 Live Packs (130 bounded files)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20270101-174457-f83768'
SHA = 'b6666553e2dc4c6caed3697f51db085b4a75c86eccadd63603f965189e6b955b'
WORK = release.ROOT / '.dev-run/m0_m5_final_20270102'

_CORE_FILES = [
    "config/carbon_factors.json",
    "scripts/mcp_green_domain_server.py",
    "src/agent/confirmation.py",
    "src/agent/energy/adherence_review.py",
    "src/agent/energy/baseline_contracts.py",
    "src/agent/energy/delegation.py",
    "src/agent/energy/intervention_review.py",
    "src/agent/energy/ipmvp_baseline.py",
    "src/agent/energy/lcc_and_pv_scheduler.py",
    "src/agent/energy/meter_and_ha_adapter.py",
    "src/agent/energy/policies.py",
    "src/agent/sandbox_runtime.py",
    "src/agent/skill_orchestrator.py",
    "src/agent/skill_router.py",
    "src/agent/tool_dispatcher.py",
    "src/agent/tools/bill_and_label_ocr.py",
    "src/agent/tools/carbon_inclusive_ledger.py",
    "src/agent/tools/energy_bill_compare.py",
    "src/agent/tools/green_consumption_lca.py",
    "src/agent/tools/low_carbon_diet_lca.py",
    "src/agent/travel/multimodal_optimizer.py",
    "src/carbon/accounting.py",
    "src/carbon/personal_account.py",
    "src/evaluation/thesis_eval_protocol.py",
    "src/mcp/client.py",
    "src/server/app.py",
    "src/server/routers/bill_ocr.py",
    "src/server/routers/skills.py",
    "src/skill_market/catalog.py",
    "src/skill_market/files.py",
    "src/skill_market/pack_workflow.py",
    "src/skill_market/packs.py",
    "src/skill_market/user_workspace.py",
    "src/utils/egress_guard.py",
    "src/utils/sandbox.py",
    "src/utils/sandbox_docker.py",
    "web/skill-market-v2.css",
    "web/skills.js",
]

_ATOMIC_SLUGS = [
    "travel-intent-intake", "travel-route-acquisition", "travel-itinerary-orchestrator",
    "travel-carbon-audit", "travel-preference-ranker", "travel-behavior-closure", "travel-delivery-presenter",
    "energy-profile-belief-sync", "energy-tariff-subsidy-lookup", "energy-feasibility-filter",
    "energy-utility-v2-ranker", "energy-behavior-closure", "energy-interactive-reporter",
    "policy-query-rewriter", "policy-3way-rrf-retriever", "policy-neo4j-ontology-reasoner", "policy-boundary-evidence-gate",
    "energy-saving-verification", "personal-carbon-account", "regional-policy-matching", "carbon-evidence-reconciler",
    "door-to-door-travel", "behavior-change-review", "home-energy-read", "appliance-lifecycle-cost",
    "green-consumption-lca", "low-carbon-diet-swap",
]

_PACK_IDS = [
    "green-policy-audit-pack",
    "personal-carbon-account-pack",
    "behavior-change-review-pack",
    "smart-home-energy-pack",
    "green-consumption-pack",
    "low-carbon-diet-pack",
]


def _collect_files() -> list[str]:
    out = list(_CORE_FILES)
    for slug in _ATOMIC_SLUGS:
        for p in sorted((release.ROOT / "skills" / slug).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                out.append(p.relative_to(release.ROOT).as_posix())
    for pid in _PACK_IDS:
        for p in sorted((release.ROOT / "packs" / pid).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                out.append(p.relative_to(release.ROOT).as_posix())
    return out


FILES = _collect_files()


def verify():
    record = release.read(release.POINTER)
    candidate = release.read(WORK / 'candidate.json')
    release.check(candidate['record'] == record, 'wrong runtime')
    root = Path(record['release'])
    release.check(release.digest(root / 'manifest.json') == candidate['manifest_sha256'], 'manifest drift')
    files = release.read(root / 'manifest.json')['files']
    release.check(all(release.info(root / k) == v for k, v in files.items()), 'file drift')
    sys.path.insert(0, str(root / 'src'))
    from server.startup_assets import _render
    home = _render(root / 'web/index.html', None)[0]

    # Read-only in-process verification on deployed release
    from skill_market.packs import DomainPackCatalog
    from skill_market.catalog import PACK_ATOMIC_SKILL_SLUGS
    from utils.egress_guard import EgressBlockedError, validate_egress_url
    from agent.tools.green_consumption_lca import check_greenwashing_claims
    from agent.tools.low_carbon_diet_lca import MEDICAL_DISCLAIMER
    from evaluation.thesis_eval_protocol import PROTOCOL_VERSION

    deployed_packs = DomainPackCatalog(root / 'packs').list_packs(include_planned=True)
    live_packs = [p for p in deployed_packs if p.get('release_status') == 'active']
    release.check(len(deployed_packs) == 8 and len(live_packs) == 8, f'expected 8/8 live packs, got {len(live_packs)}/{len(deployed_packs)}')
    release.check(len(PACK_ATOMIC_SKILL_SLUGS) == 27, f'expected 27 atomic slugs, got {len(PACK_ATOMIC_SKILL_SLUGS)}')
    for slug in PACK_ATOMIC_SKILL_SLUGS:
        release.check((root / 'skills' / slug / 'SKILL.md').is_file(), f'missing deployed atomic skill: {slug}')
    try:
        validate_egress_url('http://127.0.0.1:8001')
        release.check(False, 'egress_guard failed to block loopback')
    except EgressBlockedError:
        pass
    release.check(check_greenwashing_claims('100％ 环保')['passed'] is False, 'anti-greenwashing check failed')
    release.check(bool(MEDICAL_DISCLAIMER) and PROTOCOL_VERSION == 'm5-thesis-eval-v1', 'M5 exports missing')

    checks = {}
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/api/skills', 401, None, False),
            ('/api/packs/detail?pack_id=green-consumption-pack', 401, None, False),
            ('/i18n.js?v=19', 200, (root / 'web/i18n.js').read_text(encoding='utf-8').encode('utf-8'), True),
            ('/chat-composer-v2.css', 200, (root / 'web/chat-composer-v2.css').read_bytes(), True),
            ('/chat-composer-v2.js', 200, (root / 'web/chat-composer-v2.js').read_bytes(), True),
            ('/stream-client.js?v=20270101.1', 200, (root / 'web/stream-client.js').read_bytes(), True),
            ('/codex-stream.js?v=20270101.1', 200, (root / 'web/codex-stream.js').read_bytes(), True),
            ('/skills.js', 200, (root / 'web/skills.js').read_bytes(), True),
            ('/skill-market-v2.css', 200, (root / 'web/skill-market-v2.css').read_bytes(), True),
            ('/api/conversations', 401, None, False),
            ('/api/notes', 401, None, False),
            ('/api/runs/lookup', 401, None, False),
        ]
        for path, status, body, strict in cases:
            cmd = ['curl.exe', '-sS', '--max-time', '25', '-w', '%{http_code}']
            if path.endswith('lookup'):
                cmd += ['-H', 'Content-Type: application/json', '-d', '{}']
            r = subprocess.run(cmd + [host + path], capture_output=True, timeout=30)
            code = int(r.stdout[-3:] or 0)
            raw = r.stdout[:-3]
            ok = r.returncode == 0 and code == status
            if path == '/api/ready':
                try:
                    ok = ok and json.loads(raw).get('ready') is True
                except (ValueError, AttributeError):
                    ok = False
            if body is not None and strict:
                ok = ok and raw == body
            checks[host + path] = dict(status=code, ok=ok,
                                       sha256=hashlib.sha256(raw).hexdigest() if raw else None)
    release.check(len(checks) == 28, "verification coverage")
    state = release.ctl.status()
    http_ok = bool(checks) and all(c['ok'] for c in checks.values())
    ready = (state.get('status') == 'running' and state.get('local_ready') is True
             and Path(state.get('release', '')).resolve() == root.resolve()
             and state.get('public_url', '').rstrip('/') == 'https://greenagent.top'
             and all(release.ctl.identity_matches(state[key]) for key in ('supervisor', 'server', 'tunnel')))
    app_log_path = Path(state.get('app_log') or '')
    app_log_tail = app_log_path.read_text(encoding='utf-8', errors='replace')[-2000:] if app_log_path.is_file() else ''
    no_startup_traceback = 'Traceback (most recent call last):' not in app_log_tail
    result = dict(
        checks=checks,
        http_ok=http_ok,
        no_startup_traceback=no_startup_traceback,
        all_ok=http_ok and ready and no_startup_traceback,
        restarts=state.get('restarts'),
        local_ready=state.get('local_ready'),
        status=state.get('status'),
        release_id=record['release_id'],
        live_packs=len(live_packs),
        atomic_skills=len(PACK_ATOMIC_SKILL_SLUGS),
    )
    first = WORK / ('verification-first-' + record['release_id'] + '.json')
    if not first.exists():
        release.save(first, result)
    release.save(WORK / 'verification.json', result)
    return result


if __name__ == '__main__':
    gate.BASE, gate.SHA, gate.WORK = BASE, SHA, WORK
    release.BASE, release.WORK, release.FILES = BASE, WORK, FILES

    def original():
        before, source, files = gate.verified_base(release.POINTER)
        release.check(len(files) == 750 and len(FILES) == len(set(FILES)) == 130, 'scope count drift')
        return before, source, files

    release.original = original
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
