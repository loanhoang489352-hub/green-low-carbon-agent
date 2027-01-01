"""Trace and plan review. Reuse the existing managed release and rollback gates."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20261220-083453-0ee0b1'
SHA = '386d88347121c74c1157d721541834545ccd2941b3250c2dd106ef71c83e7dcf'
WORK = release.ROOT / '.dev-run/steps1220'
FILES = ['web/index.html', 'web/stream-client.js', 'src/server/routers/runs.py',
         'src/server/stream_runs.py', 'src/agent/core.py', 'src/agent/trace.py',
         'src/server/routers/system.py', 'web/turn-guide.js', 'web/turn-guide.css']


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
                                   ('/turn-guide.js?v=20261220.6', 200, (root/'web/turn-guide.js').read_bytes()),
                                   ('/turn-guide.css?v=20261220.6', 200, (root/'web/turn-guide.css').read_bytes()),
                                   ('/stream-client.js?v=20261220.6', 200, (root/'web/stream-client.js').read_bytes()),
                                   ('/api/runs/lookup', 401, None), ('/api/runs/test', 401, None)]:
            cmd = ['curl.exe', '-sS', '--max-time', '25', '-w', '%{http_code}']
            if path.endswith('lookup'):
                cmd += ['-H', 'Content-Type: application/json', '-d', '{}']
            r = subprocess.run(cmd + [host + path], capture_output=True, timeout=30)
            code = int(r.stdout[-3:] or 0)
            checks[host + path] = dict(status=code, ok=r.returncode == 0 and code == status and
                                       (body is None or r.stdout[:-3] == body),
                                       sha256=hashlib.sha256(r.stdout[:-3]).hexdigest() if body else None)
    state = release.ctl.status()
    result = dict(checks=checks, all_ok=all(c['ok'] for c in checks.values()),
                  restarts=state.get('restarts'), local_ready=state.get('local_ready'), status=state.get('status'))
    release.save(WORK / 'verification.json', result)
    return result


if __name__ == '__main__':
    gate.BASE, gate.SHA, gate.WORK = BASE, SHA, WORK
    release.BASE, release.WORK, release.FILES = BASE, WORK, FILES
    release.original = lambda: gate.verified_base(release.POINTER)
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    print(json.dumps(actions[sys.argv[1]](), ensure_ascii=False))
