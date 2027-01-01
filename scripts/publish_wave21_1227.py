"""Scoped managed release for Wave 21 KB, Ontology v2.5 & Local Green Wiki (2026-12-27)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20261227-052832-9b5854'
SHA = '911f9ec71e6eb10dca3fb63120c325a84dd5641197b8314c68da09cb0bdb5ce2'
WORK = release.ROOT / '.dev-run/wave21_1227'
MODIFIED_FILES = [
    "knowledge_base/sources.json",
    "src/knowledge/enterprise_ontology.py",
    "src/user_profile/wiki_store.py",
    "src/user_profile/wiki_retrieval.py",
]
NEW_FILES = [
    "knowledge_base/curated_v2/ncsc_ghg_factor_db_v2_2026.md",
    "knowledge_base/curated_v2/cpcd_lifestyle_product_lca_china.md",
    "knowledge_base/curated_v2/water_heating_winter_space_heating_china.md",
    "knowledge_base/curated_v2/international_carbon_factors_boundary_guide.md",
]
FILES = MODIFIED_FILES + NEW_FILES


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
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/eco-companion-v1.png', 200, (root / 'web/eco-companion-v1.png').read_bytes(), True),
            ('/stream-client.js?v=20261222.2', 200, (root / 'web/stream-client.js').read_bytes(), True),
            ('/travel-map.js?v=20261223.1', 200,
             (root / 'web/travel-map.js').read_text(encoding='utf-8').encode('utf-8'), True),
            ('/api/conversations', 401, None, False),
            ('/company-panel.js', 200, (root / 'web/company-panel.js').read_bytes(), True),
            ('/company-panel.css', 200, (root / 'web/company-panel.css').read_bytes(), True),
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
    release.check(len(checks) == 20, "verification coverage")
    state = release.ctl.status()
    http_ok = bool(checks) and all(c['ok'] for c in checks.values())
    ready = (state.get('status') == 'running' and state.get('local_ready') is True
             and Path(state.get('release', '')).resolve() == root.resolve()
             and state.get('public_url', '').rstrip('/') == 'https://greenagent.top'
             and all(release.ctl.identity_matches(state[key]) for key in ('supervisor', 'server', 'tunnel')))
    result = dict(checks=checks, http_ok=http_ok, all_ok=http_ok and ready,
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
        release.check(len(files) == 686 and len(FILES) == len(set(FILES)) == 8, 'scope count drift')
        release.check(set(MODIFIED_FILES) <= set(files), 'unexpected modified source')
        release.check(not (set(NEW_FILES) & set(files)), 'new file already exists in base')
        for name in MODIFIED_FILES:
            release.check(release.info(WORK / 'before' / name) == files[name], 'preimage drift ' + name)
        return before, source, files

    release.original = original
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
