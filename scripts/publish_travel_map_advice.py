"""Bounded managed release for the verified travel-map and route-advice fix."""
import json
import sqlite3
import sys

import publish_travel_skill_market as release

release.STAGE = release.ROOT / '.dev-run' / 'travel-map-advice-v2-20261206'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = ('web/index.html', 'src/agent/core.py',
                   'src/agent/travel/route_handler.py')


def backup_current_databases():
    root = release.ROOT / 'data-prod'
    sources = sorted(root.glob('*.db'))
    names = {path.name for path in sources}
    if len(sources) < 17 or not {'accounts.db', 'stream_runs.db', 'short_term.db',
                                  'feedback.db', 'user_profiles.db',
                                  'agent_experience.db'} <= names:
        raise RuntimeError('private database inventory incomplete')
    folder = release.BACKUP / 'databases'
    folder.mkdir(parents=True, exist_ok=False)
    for source in sources:
        with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as db:
            with sqlite3.connect(folder / source.name) as target:
                db.backup(target)
                if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise RuntimeError('private database backup failed: ' + source.name)
    if {path.name for path in root.glob('*.db')} != names:
        raise RuntimeError('private database inventory changed during backup')
    return len(sources)


release.backup_private_databases = backup_current_databases

if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) == 2 else ''
    if action == 'build':
        result = release.build()
    elif action == 'preflight':
        active, old, new, state = release.inspect()
        result = {'status': 'preflight_passed', 'run_id': state['run_id'],
                  'old_count': len(old), 'new_count': len(new)}
    elif action == 'apply':
        result = release.apply()
    elif action == 'rollback':
        result = release.rollback()
    else:
        raise SystemExit('use build, preflight, apply or rollback')
    print(json.dumps(result, ensure_ascii=False))
