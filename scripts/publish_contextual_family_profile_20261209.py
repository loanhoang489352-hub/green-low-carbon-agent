"""Bounded managed release for contextual household profile correction."""
import json
import sys

import publish_agent_efficiency_travel_feedback as previous
import publish_travel_skill_market as release

release.STAGE = release.ROOT / '.dev-run' / 'contextual-family-profile-20261209'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = (
    'src/agent/core.py',
    'src/user_profile/conversation_facts.py',
    'src/agent/skills/profile_mining_skill.py',
    'src/agent/energy/personalization.py',
    'src/agent/slots.py',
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
