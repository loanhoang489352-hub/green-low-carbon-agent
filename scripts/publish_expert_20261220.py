"""Profile synchronization and action reports. Reuse the managed switch, test receipt and backup gates."""
import json
from pathlib import Path
import sys

import publish_memory_continuity_20261219 as release


BASE = '20261220-025156-269d90'
SHA = '0ed83574afa2fd35645092084b0379d6034fdd3f41df7ef52386c2b1e5d5ed92'
WORK = release.ROOT / '.dev-run/expert-1220'
FILES = 'src/server/app.py src/user_profile/live_sync.py src/user_profile/user_profile.py src/server/routers/utility_prefs.py src/user_profile/wiki_retrieval.py web/utility-mixer.js web/index.html web/beta-features.js src/user_profile/utility_prefs.py src/agent/html_reporter.py src/agent/templates/energy_plan_report.html src/agent/travel_reporter.py src/agent/templates/travel_plan_report.html'.split()


def verified_base(pointer):
    before = release.read(pointer)
    source = (release.POINTER.parent / 'releases' / BASE).resolve()
    release.check(before['release_id'] == BASE and Path(before['release']).resolve() == source
                  and Path(before['data_dir']).resolve() == release.ROOT / 'data-prod'
                  and before['port'] == 8001, 'wrong release baseline')
    release.check(release.digest(source / 'manifest.json') == SHA, 'baseline manifest drift')
    files = release.read(source / 'manifest.json')['files']
    release.check(all(release.info(source / k) == v for k, v in files.items()), 'baseline file drift')
    return before, source, files


def rollback():
    previous, _, _ = verified_base(WORK / 'previous.json')
    return release.switch(release.read(WORK / 'candidate.json')['record'], previous)


def verify():
    from publish_memory_continuity_20261219 import read, check, save, digest, POINTER, ctl
    import subprocess, hashlib

    candidate = read(WORK/'candidate.json')
    record = candidate['record']
    check(record == read(POINTER), 'wrong release')
    target = Path(record['release'])
    check(digest(target/'manifest.json') == candidate['manifest_sha256'], 'published manifest drift')
    files = read(target/'manifest.json')['files']
    check(all(release.info(target/k) == v for k, v in files.items()), 'published file drift')
    tests={}
    for host in ['http://127.0.0.1:8001','https://greenagent.top']:
        for path in ['/api/ready','/memory-continuity.js','/energy-card.js','/theory-showcase.js','/travel-map.js','/codex-ui.css','/api/memory/overview','/api/memory/export-obsidian','/api/conversations','/api/memory/pin','/api/memory/forget','/api/memory/correct','/api/memory/remember']:
            url=host+path
            static = not path.startswith('/api/')
            if static:
                url+='?v=20261219.3'
            post=path.split('/')[-1] in ('pin','forget','correct','remember')
            cmd=['curl.exe','-sS','--max-time','15','-w','%{http_code}']
            if post:cmd+=['-H','Content-Type: application/json','-d','{}']
            r=subprocess.run(cmd+[url],capture_output=True,timeout=18)
            status=int(r.stdout[-3:] or 0)
            valid=status==(200 if static or path=='/api/ready' else 401)
            hashes = {}
            if static:
                asset = target/'web'/path[1:]
                # The dedicated travel_map_js handler reads in UTF-8 text mode.
                # All other registered assets use the binary asset handler.
                wire = (asset.read_text(encoding='utf-8').encode('utf-8')
                        if path == '/travel-map.js' else asset.read_bytes())
                hashes = dict(file_sha256=digest(asset), expected_wire_sha256=hashlib.sha256(wire).hexdigest(),
                              response_sha256=hashlib.sha256(r.stdout[:-3]).hexdigest())
                valid = valid and wire == r.stdout[:-3]
            tests[url]={'status':status,'ok':valid,**hashes}
    state=ctl.status()
    result=dict(checks=tests,all_ok=all(t['ok'] for t in tests.values()), restarts=state.get('restarts'),
                run_id=state.get('run_id'), local_ready=state.get('local_ready'),status=state.get('status'))
    save(WORK/'verification.json',result)
    return result


if __name__ == '__main__':
    release.BASE, release.WORK, release.FILES = BASE, WORK, FILES
    release.original = lambda: verified_base(release.POINTER)
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': verify, 'rollback': rollback}
    print(json.dumps(actions[sys.argv[1]](), ensure_ascii=False))
