"""Scoped managed release for 5 Real-World Optimization Fixes, Harness/Loop/RSI Trace, Personal Workspace & Fullscreen Modals (16 bounded target files)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20270101-143804-4a037b'
SHA = '730ecde36609d20a8c17ffdc2e8cdcbe7173c198748f1f3751cb3e980e8d6d7d'
WORK = release.ROOT / '.dev-run/opt_fixes_20270101'
FILES = [
    # Modified product files (14)
    "src/agent/core.py",
    "src/agent/templates/travel_plan_report.html",
    "src/server/routers/skills.py",
    "src/server/stream_runs.py",
    "src/skill_market/catalog.py",
    "src/skill_market/files.py",
    "src/skill_market/loader.py",
    "web/chat-composer-v2.css",
    "web/chat-composer-v2.js",
    "web/i18n.js",
    "web/index.html",
    "web/skill-market-v2.css",
    "web/skills.js",
    "web/stream-client.js",
    # Newly added product files (2)
    "src/agent/execution_trace_v2.py",
    "src/skill_market/user_workspace.py",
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

    # Read-only in-process checks on deployed release
    from agent.execution_trace_v2 import build_structured_trace
    from skill_market.user_workspace import UserWorkspaceError
    tr = build_structured_trace(intent='travel', tool_result={'routes': [{'type': '地铁'}]})
    release.check(tr['pack_id'] == 'low-carbon-travel-pack' and len(tr['steps']) == 4, 'structured_trace mismatch')
    tpl = (root / 'src/agent/templates/travel_plan_report.html').read_text(encoding='utf-8')
    release.check('report-col-main' in tpl and 'report-col-side' in tpl, 'report layout fix missing')
    release.check(UserWorkspaceError is not None, 'user_workspace missing')

    checks = {}
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/api/skills', 401, None, False),
            ('/api/packs/detail?pack_id=low-carbon-travel-pack', 401, None, False),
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
    result = dict(
        checks=checks,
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
        release.check(len(files) == 722 and len(FILES) == len(set(FILES)) == 16, 'scope count drift')
        return before, source, files

    release.original = original
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
