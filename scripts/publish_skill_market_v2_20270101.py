"""Scoped managed release for P0 Install Fix, skill-creator Audit, Pack JSON Workflow & Skill Market v2 UI (28 bounded target files)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20270101-125936-1732e1'
SHA = 'cc741e59d476e2345ad12425cbfcb4eadd22e15586cf757a349c831b80f5a6de'
WORK = release.ROOT / '.dev-run/skill_market_v2_20270101'
FILES = [
    # Modified product files (11)
    "src/server/app.py",
    "src/server/routers/skills.py",
    "src/server/routers/system.py",
    "src/skill_market/catalog.py",
    "src/skill_market/files.py",
    "src/skill_market/packs.py",
    "skills/profile-intake/SKILL.md",
    "skills/profile-mining/SKILL.md",
    "skills/typesafe-ai/SKILL.md",
    "web/index.html",
    "web/skills.js",
    # Newly added product files (17)
    "src/skill_market/pack_workflow.py",
    "skills/typesafe-ai/references/usage-boundaries.md",
    "web/skill-market-v2.css",
    "packs/low-carbon-travel-pack/workflow.json",
    "packs/low-carbon-travel-pack/global_requirements/platform.md",
    "packs/low-carbon-travel-pack/global_requirements/business.md",
    "packs/low-carbon-travel-pack/stage_specs/01-需求澄清阶段/clarification-spec.md",
    "packs/low-carbon-travel-pack/stage_specs/02-路线与数据核验阶段/route-verify-spec.md",
    "packs/low-carbon-travel-pack/stage_specs/03-碳排对比与排序阶段/carbon-rank-spec.md",
    "packs/low-carbon-travel-pack/stage_specs/04-报告交付与复盘阶段/report-deliver-spec.md",
    "packs/household-energy-pack/workflow.json",
    "packs/household-energy-pack/global_requirements/platform.md",
    "packs/household-energy-pack/global_requirements/business.md",
    "packs/household-energy-pack/stage_specs/01-家庭画像与基线阶段/baseline-spec.md",
    "packs/household-energy-pack/stage_specs/02-电价国补与可行性阶段/tariff-subsidy-spec.md",
    "packs/household-energy-pack/stage_specs/03-效用排序与障碍自救阶段/ranking-barrier-spec.md",
    "packs/household-energy-pack/stage_specs/04-节能报告交付阶段/energy-report-spec.md",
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

    # Read-only in-process verification of deployed release's P0 fix + Pack 4-Tab contract
    from server.app import _public_gateway_blocks
    import os
    old_pg = os.environ.get('PUBLIC_GATEWAY')
    try:
        os.environ['PUBLIC_GATEWAY'] = 'true'
        release.check(_public_gateway_blocks('POST', '/api/skills/install') is False, 'P0 install route still blocked')
        release.check(_public_gateway_blocks('POST', '/api/skills/catalog/refresh') is True, 'remote refresh must stay blocked')
    finally:
        if old_pg is None:
            os.environ.pop('PUBLIC_GATEWAY', None)
        else:
            os.environ['PUBLIC_GATEWAY'] = old_pg

    from skill_market.catalog import SkillCatalog
    from skill_market.pack_workflow import load_pack_four_tabs
    _cat = SkillCatalog.__new__(SkillCatalog)
    _local = _cat.local_entries()
    _ext = [s for s in _local if s.get('name') == 'low-carbon-travel']
    release.check(len(_ext) == 1 and _ext[0].get('version') == '1.5.2'
                  and _ext[0].get('gate') == 'approved'
                  and _ext[0].get('source') == 'local:skills/low-carbon-travel',
                  'deployed low-carbon-travel v1.5.2 catalog mismatch')
    _tabs_travel = load_pack_four_tabs(root / 'packs/low-carbon-travel-pack')
    _tabs_energy = load_pack_four_tabs(root / 'packs/household-energy-pack')
    release.check(len(_tabs_travel['workflow']['steps']) >= 4 and len(_tabs_energy['workflow']['steps']) >= 4,
                  'pack four_tabs missing steps')

    checks = {}
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/api/skills', 401, None, False),
            ('/api/packs/detail?pack_id=low-carbon-travel-pack', 401, None, False),
            ('/skills.js', 200, (root / 'web/skills.js').read_bytes(), True),
            ('/skill-market-v2.css', 200, (root / 'web/skill-market-v2.css').read_bytes(), True),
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
    release.check(len(checks) == 26, "verification coverage")
    state = release.ctl.status()
    http_ok = bool(checks) and all(c['ok'] for c in checks.values())
    ready = (state.get('status') == 'running' and state.get('local_ready') is True
             and Path(state.get('release', '')).resolve() == root.resolve()
             and state.get('public_url', '').rstrip('/') == 'https://greenagent.top'
             and all(release.ctl.identity_matches(state[key]) for key in ('supervisor', 'server', 'tunnel')))
    result = dict(
        checks=checks,
        deployed_inprocess_checks={
            'p0_install_route_allowed': True,
            'local_travel_source': _ext[0]['source'],
            'travel_pack_steps': len(_tabs_travel['workflow']['steps']),
            'energy_pack_steps': len(_tabs_energy['workflow']['steps']),
        },
        http_ok=http_ok,
        all_ok=http_ok and ready,
        restarts=state.get('restarts'),
        local_ready=state.get('local_ready'),
        status=state.get('status'),
        release_id=record['release_id'],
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
        release.check(len(files) == 703 and len(FILES) == len(set(FILES)) == 28, 'scope count drift')
        return before, source, files

    release.original = original
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
