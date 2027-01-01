"""Scoped managed release for Continuity, Context, Memory, Skills & Market (2027-01-01, 42 bounded target files)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20261231-022242-79ce66'
SHA = '5d3ab620e398712ed7f8c1c446b9c0a1a00f3bbdbb8f09852fd27334cb246a95'
WORK = release.ROOT / '.dev-run/continuity_skills_20270101'
FILES = [
    # Modified product files (29)
    "config/skill_market_local_reviewed.json",
    "src/agent/context_budget.py",
    "src/agent/core.py",
    "src/agent/domain_execution.py",
    "src/agent/experience.py",
    "src/agent/routing/task_context.py",
    "src/agent/skill_router.py",
    "src/agent/tool_dispatcher.py",
    "src/agent/travel/handler.py",
    "src/agent/travel/itinerary.py",
    "src/agent/travel/itinerary_plan_check.py",
    "src/agent/travel/selection.py",
    "src/agent/turn_runtime.py",
    "src/memory/archive_search.py",
    "src/memory/codex_memory.py",
    "src/memory/consolidation.py",
    "src/memory/long_term.py",
    "src/memory/structured.py",
    "src/server/routers/skills.py",
    "src/skill_market/catalog.py",
    "src/skill_market/installer.py",
    "src/skill_market/loader.py",
    "src/user_profile/conversation_facts.py",
    "src/user_profile/domain_mining.py",
    "src/user_profile/domains.py",
    "src/user_profile/graph_store.py",
    "web/codex-ui.css",
    "web/index.html",
    "web/skills.js",
    # Newly added product runtime & 3-tier Agent Skills files (13)
    "src/agent/travel/operation.py",
    "src/agent/skill_orchestrator.py",
    "src/memory/deletion_proof.py",
    "skills/energy-planning/references/appliance-baseline.md",
    "skills/energy-planning/references/report-contract.md",
    "skills/policy-query/references/evidence-grading.md",
    "skills/carbon-accounting/SKILL.md",
    "skills/carbon-accounting/references/factor-boundaries.md",
    "skills/carbon-accounting/references/report-export.md",
    "skills/daily-behavior-coaching/SKILL.md",
    "skills/daily-behavior-coaching/references/ttm-if-then.md",
    "skills/memory-continuity/SKILL.md",
    "skills/memory-continuity/references/retraction-and-isolation.md",
]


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
    checks = {}
    skills_snapshot = {}
    # Read-only in-process verification of deployed release's SkillCatalog (zero writes to prod DB)
    from skill_market.catalog import SkillCatalog
    _cat = SkillCatalog.__new__(SkillCatalog)
    _local = _cat.local_entries()
    _ext = [s for s in _local if s.get('name') == 'low-carbon-travel']
    _sys = _cat.system_entries()
    release.check(len(_ext) == 1 and _ext[0].get('version') == '1.5.2' and _ext[0].get('gate') == 'approved',
                  'deployed low-carbon-travel v1.5.2 gate mismatch')
    skills_snapshot['deployed_release_catalog'] = {
        'local_travel': {'name': _ext[0]['name'], 'version': _ext[0]['version'], 'gate': _ext[0]['gate'], 'scope': _ext[0]['scope']},
        'system_guides': [s.get('name') for s in _sys],
    }
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/api/skills', 401, None, False),
            ('/skills.js', 200, (root / 'web/skills.js').read_bytes(), True),
            ('/codex-ui.css', 200, (root / 'web/codex-ui.css').read_bytes(), True),
            ('/eco-companion-v1.png', 200, (root / 'web/eco-companion-v1.png').read_bytes(), True),
            ('/stream-client.js?v=20261222.2', 200, (root / 'web/stream-client.js').read_bytes(), True),
            ('/company-panel.js', 200, (root / 'web/company-panel.js').read_bytes(), True),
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
    release.check(len(checks) == 22, "verification coverage")
    state = release.ctl.status()
    http_ok = bool(checks) and all(c['ok'] for c in checks.values())
    ready = (state.get('status') == 'running' and state.get('local_ready') is True
             and Path(state.get('release', '')).resolve() == root.resolve()
             and state.get('public_url', '').rstrip('/') == 'https://greenagent.top'
             and all(release.ctl.identity_matches(state[key]) for key in ('supervisor', 'server', 'tunnel')))
    result = dict(checks=checks, skills_snapshot=skills_snapshot, http_ok=http_ok, all_ok=http_ok and ready,
                  restarts=state.get('restarts'), local_ready=state.get('local_ready'), status=state.get('status'))
    result['release_id'] = record['release_id']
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
        release.check(len(files) == 690 and len(FILES) == len(set(FILES)) == 42, 'scope count drift')
        return before, source, files

    release.original = original
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
