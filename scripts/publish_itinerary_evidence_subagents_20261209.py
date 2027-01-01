"""Bounded managed release of itinerary plan checks and read-only specialists."""
import json
import sys

import publish_agent_efficiency_travel_feedback as previous
import publish_travel_skill_market as release


release.STAGE = release.ROOT / '.dev-run' / 'itinerary-evidence-subagents-20261209'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = (
    'src/agent/travel/handler.py',
    'src/agent/travel/journey.py',
    'src/agent/travel/itinerary_plan_check.py',
    'src/agent/travel/evidence_subagents.py',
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
