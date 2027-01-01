"""Three-file startup fix. Reuse the managed switch, test receipt and backup gates."""
import json
from pathlib import Path
import sys

import publish_memory_continuity_20261219 as release


BASE = '20261219-033404-e78311'
SHA = '9c8630f94d27b44514353e062175b4ab6a1a7ec8cf2689cc7a8968a51537c3d0'
WORK = release.ROOT / '.dev-run/startup-fix-1219'
FILES = ['web/index.html', 'src/server/routers/system.py', 'src/server/startup_assets.py']


def verified_base(pointer):
    before = release.read(pointer)
    source = (release.POINTER.parent / 'releases' / BASE).resolve()
    release.check(before['release_id'] == BASE and Path(before['release']).resolve() == source
                  and Path(before['data_dir']).resolve() == release.ROOT / 'data-prod'
                  and before['port'] == 8001, 'wrong startup baseline')
    release.check(release.digest(source / 'manifest.json') == SHA, 'baseline manifest drift')
    files = release.read(source / 'manifest.json')['files']
    release.check(all(release.info(source / k) == v for k, v in files.items()), 'baseline file drift')
    return before, source, files


def rollback():
    previous, _, _ = verified_base(WORK / 'previous.json')
    return release.switch(release.read(WORK / 'candidate.json')['record'], previous)


if __name__ == '__main__':
    release.BASE, release.WORK, release.FILES = BASE, WORK, FILES
    release.original = lambda: verified_base(release.POINTER)
    actions = {'build': release.build, 'preflight': lambda: release.preflight()[0],
               'apply': release.apply, 'verify': release.verify, 'rollback': rollback}
    print(json.dumps(actions[sys.argv[1]](), ensure_ascii=False))
