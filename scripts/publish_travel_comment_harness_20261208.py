"""Bounded managed release of the verified comment and harness fixes."""
import json
import sys

import publish_agent_efficiency_travel_feedback as previous
import publish_travel_skill_market as release


release.STAGE = release.ROOT / '.dev-run' / 'travel-comment-harness-20261208'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = (
    'src/agent/travel/handler.py', 'src/agent/travel/intake.py',
    'src/agent/travel/itinerary.py', 'src/agent/travel/journey.py',
    'src/agent/travel/presentation.py', 'src/agent/travel/reading.py',
    'src/agent/tools/registry.py', 'src/plugin_system/loader.py',
    'skills/low-carbon-travel/assets/report.js',
    'config/skill_market_local_reviewed.json', 'web/index.html',
)
release.backup_private_databases = previous.baseline.backup_current_databases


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
