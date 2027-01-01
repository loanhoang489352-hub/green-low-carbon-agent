"""Company multi-agent layer (feature-flagged). Managed release on top of 20261220-161944-6ca914."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20261220-161944-6ca914'
SHA = 'a7bc90fa3bfd2e3e3f83558de5afbd5af4099e44552a878690b7db8b245968d1'
WORK = release.ROOT / '.dev-run/company1221'
FILES = [
    'src/agent/company/__init__.py',
    'src/agent/company/org.py',
    'src/agent/company/events.py',
    'src/agent/company/tickets.py',
    'src/agent/company/scope.py',
    'src/agent/company/policy.py',
    'src/agent/company/orchestrator.py',
    'src/agent/company/delegate.py',
    'src/agent/company/adapters/__init__.py',
    'src/agent/company/adapters/travel.py',
    'src/agent/company/adapters/energy.py',
    'src/agent/core.py',
    'src/server/stream_runs.py',
    'src/server/routers/system.py',
    'web/stream-client.js',
    'web/company-panel.js',
    'web/company-panel.css',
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
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/stream-client.js?v=20261220.6', 200, (root / 'web/stream-client.js').read_bytes(), True),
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
            if body is not None and strict:
                ok = ok and raw == body
            checks[host + path] = dict(status=code, ok=ok,
                                       sha256=hashlib.sha256(raw).hexdigest() if raw else None)
    state = release.ctl.status()
    http_ok = bool(checks) and all(c['ok'] for c in checks.values())
    ready = state.get('status') == 'running' and state.get('local_ready') is True
    result = dict(checks=checks, http_ok=http_ok, all_ok=http_ok and ready,
                  restarts=state.get('restarts'), local_ready=state.get('local_ready'), status=state.get('status'))
    release.save(WORK / 'verification.json', result)
    return result


if __name__ == '__main__':
    gate.BASE, gate.SHA, gate.WORK = BASE, SHA, WORK
    release.BASE, release.WORK, release.FILES = BASE, WORK, FILES
    release.original = lambda: gate.verified_base(release.POINTER)
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
