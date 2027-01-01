"""Publish the bounded companion generation error and image-key repair."""
import json
import sys

import publish_travel_map_advice as baseline
import publish_travel_skill_market as release

release.STAGE = release.ROOT / '.dev-run' / 'companion-key-error-20261206'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = (
    'src/llm/user_keys.py',
    'src/server/routers/companion.py',
    'web/pet-companion.js',
    'web/pet-companion.css',
    'web/index.html',
)
release.backup_private_databases = baseline.backup_current_databases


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
