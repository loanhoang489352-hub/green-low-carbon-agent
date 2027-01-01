"""Ship the verified optimization batch: outbox, retrieval cold-skip + warmup,
travel focus/route/metrics fixes. Reuse the managed release and rollback gates."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20261220-102237-0fb741'
SHA = '7bb08d868c4db98b4313ec8362d097f937063441af0648043f6c413b193bc40f'
WORK = release.ROOT / '.dev-run/opt1220'
FILES = [
    'src/agent/commands.py',
    'src/memory/short_term.py',
    'src/rag/rag_engine.py',
    'src/server/agent_warmup.py',
    'web/index.html',
    'web/travel-map.js',
    'web/theory-showcase.js',
]


def verification_summary(checks, state):
    http_ok = bool(checks) and all(c.get('ok') is True for c in checks.values())
    ready = state.get('status') == 'running' and state.get('local_ready') is True
    return dict(http_ok=http_ok, all_ok=http_ok and ready)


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
            ('/turn-guide.js?v=20261220.7', 200, (root / 'web/turn-guide.js').read_bytes(), True),
            ('/stream-client.js?v=20261220.6', 200, (root / 'web/stream-client.js').read_bytes(), True),
            ('/travel-map.js', 200, None, False),
            ('/theory-showcase.js', 200, None, False),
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
            if path in ('/travel-map.js', '/theory-showcase.js'):
                ok = ok and len(raw) > 0
            checks[host + path] = dict(status=code, ok=ok,
                                       sha256=hashlib.sha256(raw).hexdigest() if raw else None)
    state = release.ctl.status()
    result = dict(checks=checks, **verification_summary(checks, state),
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
