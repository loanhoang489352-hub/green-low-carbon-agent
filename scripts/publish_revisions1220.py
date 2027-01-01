"""Explicit plan storage and comparison. Reuse the existing managed release and rollback gates."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20261220-085318-1ccc62'
SHA = 'd2a8cb7b31bbabfb8a5005a8b29fa4d1c2e5377d9f59d882264d202821218cd0'
WORK = release.ROOT / '.dev-run/revisions1220'
FILES = ['web/index.html', 'web/turn-guide.js', 'web/turn-guide.css']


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
    release.check(all(release.info(root/k) == v for k, v in files.items()), 'file drift')
    sys.path.insert(0, str(root / 'src'))
    from server.startup_assets import _render
    home = _render(root / 'web/index.html', None)[0]
    checks = {}
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        for path, status, body in [('/', 200, home), ('/api/ready', 200, None),
                                   ('/turn-guide.js?v=20261220.7', 200, (root/'web/turn-guide.js').read_bytes()),
                                   ('/turn-guide.css?v=20261220.7', 200, (root/'web/turn-guide.css').read_bytes()),
                                   ('/stream-client.js?v=20261220.6', 200, (root/'web/stream-client.js').read_bytes()),
                                   ('/api/notes', 401, None), ('/api/runs/lookup', 401, None), ('/api/runs/test', 401, None)]:
            cmd = ['curl.exe', '-sS', '--max-time', '25', '-w', '%{http_code}']
            if path.endswith('lookup'):
                cmd += ['-H', 'Content-Type: application/json', '-d', '{}']
            r = subprocess.run(cmd + [host + path], capture_output=True, timeout=30)
            code = int(r.stdout[-3:] or 0)
            checks[host + path] = dict(status=code, ok=r.returncode == 0 and code == status and
                                       (body is None or r.stdout[:-3] == body),
                                       sha256=hashlib.sha256(r.stdout[:-3]).hexdigest() if body else None)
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
