"""Scoped managed release for Chat Composer v2, End-to-End True Streaming & Streaming Visibility (12 bounded target files)."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import publish_distinct_20261220 as gate
import publish_memory_continuity_20261219 as release

BASE = '20270101-141635-3c679a'
SHA = 'fdbb65d2a30494fb11d4fff6ebf316e012b92a82a8eb72602d8ebfb9317120f0'
WORK = release.ROOT / '.dev-run/chat_stream_v2_20270101'
FILES = [
    # Modified product files (10)
    "src/llm/client.py",
    "src/agent/tool_runtime.py",
    "src/agent/tool_dispatcher.py",
    "src/agent/core.py",
    "src/server/stream_runs.py",
    "src/server/routers/runs.py",
    "src/server/routers/system.py",
    "web/index.html",
    "web/stream-client.js",
    "web/codex-stream.js",
    # Newly added product files (2)
    "web/chat-composer-v2.css",
    "web/chat-composer-v2.js",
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

    # Read-only in-process check that true streaming symbols are present in deployed release
    from llm.client import LLMClient
    from server.stream_runs import EVENT_STAGE, EVENT_CONTEXT_USAGE
    release.check(hasattr(LLMClient, 'chat_stream_with_tools'), 'missing chat_stream_with_tools')
    release.check(EVENT_STAGE == 'stage' and EVENT_CONTEXT_USAGE == 'context_usage', 'missing streaming events')

    checks = {}
    for host in ['http://127.0.0.1:8001', 'https://greenagent.top']:
        cases = [
            ('/', 200, home, True),
            ('/api/ready', 200, None, False),
            ('/api/skills', 401, None, False),
            ('/api/packs/detail?pack_id=low-carbon-travel-pack', 401, None, False),
            ('/chat-composer-v2.css', 200, (root / 'web/chat-composer-v2.css').read_bytes(), True),
            ('/chat-composer-v2.js', 200, (root / 'web/chat-composer-v2.js').read_bytes(), True),
            ('/stream-client.js?v=20270101.1', 200, (root / 'web/stream-client.js').read_bytes(), True),
            ('/codex-stream.js?v=20270101.1', 200, (root / 'web/codex-stream.js').read_bytes(), True),
            ('/skills.js', 200, (root / 'web/skills.js').read_bytes(), True),
            ('/skill-market-v2.css', 200, (root / 'web/skill-market-v2.css').read_bytes(), True),
            ('/codex-ui.css', 200, (root / 'web/codex-ui.css').read_bytes(), True),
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
        release.check(len(files) == 720 and len(FILES) == len(set(FILES)) == 12, 'scope count drift')
        return before, source, files

    release.original = original
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': gate.rollback}
    result = actions[sys.argv[1]]()
    print(json.dumps(result, ensure_ascii=False))
    if sys.argv[1] == 'verify' and not result['all_ok']:
        sys.exit(1)
