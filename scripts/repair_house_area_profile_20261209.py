"""Guarded one-account repair of the verified current-home area statement."""
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import os
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data-prod'
sys.path.insert(0, str(ROOT / 'src'))
os.environ['DATA_DIR'] = str(DATA)


def ro(name):
    return sqlite3.connect((DATA / name).resolve().as_uri() + '?mode=ro', uri=True)


def inspect():
    from user_profile.domain_mining import extract_domain_facts
    with ro('stream_runs.db') as db:
        matches = []
        for run_id, user_id, created, request in db.execute(
                'SELECT stream_id,user_id,created_at,request_json FROM stream_runs'):
            message = json.loads(request or '{}').get('message') or ''
            if message == '我家换了一套120平的房子':
                matches.append((run_id, user_id, created, message))
        if len(matches) != 1:
            raise RuntimeError('target_run_not_unique')
        run_id, user_id, created, message = matches[0]
        for (request,) in db.execute('SELECT request_json FROM stream_runs WHERE user_id=? AND created_at>?',
                                     (user_id, created)):
            later = json.loads(request or '{}').get('message') or ''
            if any(term in later for term in ('面积', '平米', '平方米', '㎡', '平的房子')):
                raise RuntimeError('later_area_statement_requires_review')
    facts = [item for item in extract_domain_facts(message) if item['field'] == 'home_size_sqm']
    if len(facts) != 1 or facts[0]['value'] != 120.0:
        raise RuntimeError('target_fact_not_extracted')
    with ro('user_profiles.db') as db:
        row = db.execute('SELECT profile_data,updated_at FROM user_profiles WHERE user_id=?', (user_id,)).fetchone()
    if row is None:
        raise RuntimeError('profile_missing')
    profile, revision = json.loads(row[0]), row[1]
    usage = (profile.get('behavior_profile') or {}).get('home_energy_usage') or {}
    with ro('households.db') as db:
        row = db.execute('SELECT profile_json FROM household_profiles WHERE user_id=?', (user_id,)).fetchone()
    if row is None or usage.get('home_size_sqm') != 90 or json.loads(row[0]).get('home_size_sqm') != 90:
        raise RuntimeError('area_precondition_changed')
    return run_id, user_id, message, revision


def backup(name, target):
    with ro(name) as source, sqlite3.connect(target) as destination:
        source.backup(destination)
        if destination.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('backup_invalid')


def main():
    action = sys.argv[1] if len(sys.argv) == 2 else ''
    if action not in ('inspect', 'apply'):
        raise SystemExit('use inspect or apply')
    run_id, user_id, message, revision = inspect()
    digest = hashlib.sha256(run_id.encode()).hexdigest()[:16]
    if action == 'inspect':
        print(json.dumps({'status': 'ready', 'run_digest': digest, 'revision': revision, 'old': 90, 'new': 120}))
        return
    folder = ROOT / '.dev-run' / 'refinement-20261209' / 'area-backup' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    folder.mkdir(parents=True, exist_ok=False)
    for name in ('user_profiles.db', 'households.db'):
        backup(name, folder / name)
    if inspect()[3] != revision:
        raise RuntimeError('profile_revision_changed')
    from user_profile.user_profile import UserProfileManager
    from user_profile.conversation_facts import apply_explicit_profile_updates
    from agent.energy.personalization import refresh_household_snapshot
    manager = UserProfileManager(DATA / 'user_profiles.db')
    result = apply_explicit_profile_updates(manager, user_id, message)
    if 'behavior_profile.home_energy_usage.home_size_sqm' not in result['updated_fields']:
        raise RuntimeError('canonical_area_commit_missing')
    if not refresh_household_snapshot(manager, user_id):
        raise RuntimeError('household_snapshot_refresh_failed')
    with ro('households.db') as db:
        row = db.execute('SELECT profile_json FROM household_profiles WHERE user_id=?', (user_id,)).fetchone()
    if json.loads(row[0]).get('home_size_sqm') != 120:
        raise RuntimeError('verification_failed')
    receipt = {'status': 'repaired', 'run_digest': digest, 'old': 90, 'new': 120,
               'backup_dir': str(folder.relative_to(ROOT)).replace('\\', '/')}
    (folder / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    main()
