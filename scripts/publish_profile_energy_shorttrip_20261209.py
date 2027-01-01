"""Bounded release of profile, energy report, and short-trip fixes."""
import json
import sys
import publish_agent_efficiency_travel_feedback as previous
import publish_travel_skill_market as release

release.STAGE = release.ROOT / '.dev-run' / 'refinement-20261209' / 'publication'
release.CANDIDATE = release.STAGE / 'candidate'
release.BACKUP = release.STAGE / 'backup'
release.RECEIPT = release.STAGE / 'publication.json'
release.TARGETS = (
    'src/agent/core.py', 'src/user_profile/domain_mining.py',
    'src/agent/energy/handler.py', 'src/agent/energy/response.py',
    'src/agent/templates/energy_plan_report.html',
    'src/agent/travel/plan_check.py', 'src/agent/travel/journey.py',
)
release.backup_private_databases = previous.baseline.backup_current_databases

if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) == 2 else ''
    if action == 'build': result = release.build()
    elif action == 'preflight':
        active, old, new, state = release.inspect()
        result = {'status': 'preflight_passed', 'run_id': state['run_id'],
                  'old_count': len(old), 'new_count': len(new)}
    elif action == 'apply': result = release.apply()
    elif action == 'rollback': result = release.rollback()
    else: raise SystemExit('use build, preflight, apply or rollback')
    print(json.dumps(result, ensure_ascii=False))
