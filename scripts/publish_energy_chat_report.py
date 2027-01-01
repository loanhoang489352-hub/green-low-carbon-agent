"""Publish the bounded household chat-report parity repair."""
import json
import sys

import publish_travel_map_advice as prior

release = prior.release
release.STAGE = release.ROOT / '.dev-run' / 'energy-chat-report-20261206'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = ('web/index.html', 'web/energy-report.js', 'src/server/routers/system.py')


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
