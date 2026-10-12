"""Explicit, backed-up recovery across environments using stable account identity.

Never used in request handling. Current target fields and explicit clears win.
Legacy values remain unconfirmed; this is not new user testimony.
"""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def _read_db(path):
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _identity(directory, username):
    with _read_db(directory / 'accounts.db') as db:
        row = db.execute('SELECT a.account_id,p.user_id FROM accounts a '
            'JOIN account_profiles p ON p.account_id=a.account_id '
            'WHERE a.username=? AND a.is_active=1', (username,)).fetchone()
    if row is None:
        raise ValueError('account_or_profile_link_missing')
    return dict(row)


def _stored(directory, user_id):
    path = directory / 'households.db'
    if not path.is_file():
        return None
    with _read_db(path) as db:
        row = db.execute('SELECT profile_json FROM household_profiles WHERE user_id=?', (user_id,)).fetchone()
    return json.loads(row[0]) if row else None


def recover_household(source_directory, target_directory, username, *, apply=False, backup_root=None):
    from agent.energy.models import HouseholdProfile
    from agent.energy.personalization import FIELDS, resolve_profile
    from user_profile.graph_store import SQLiteGraphStore
    source, target = Path(source_directory).resolve(), Path(target_directory).resolve()
    if source == target:
        raise ValueError('source_and_target_must_differ')
    old, current = _identity(source, username), _identity(target, username)
    if old['account_id'] != current['account_id']:
        raise ValueError('stable_account_identity_mismatch')
    with _read_db(source / 'user_profiles.db') as db:
        row = db.execute('SELECT profile_data FROM user_profiles WHERE user_id=?', (old['user_id'],)).fetchone()
    if row is None:
        raise ValueError('source_profile_missing')
    old_stored = _stored(source, old['user_id'])
    legacy, legacy_sources = resolve_profile(old['user_id'], json.loads(row[0]),
        HouseholdProfile.from_dict(old_stored) if old_stored else None)
    report = {'account_id': current['account_id'], 'source_user_id': old['user_id'],
              'target_user_id': current['user_id'], 'changed_fields': [], 'applied': False}
    profile_path, household_path = target / 'user_profiles.db', target / 'households.db'
    with sqlite3.connect(profile_path) as db:
        db.row_factory = sqlite3.Row
        db.execute('ATTACH DATABASE ? AS household_target', (str(household_path),))
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute('SELECT profile_data FROM user_profiles WHERE user_id=?', (current['user_id'],)).fetchone()
            if row is None:
                raise ValueError('target_profile_missing')
            main = json.loads(row[0])
            house_row = db.execute('SELECT profile_json,delegation_level FROM household_target.household_profiles WHERE user_id=?', (current['user_id'],)).fetchone()
            existing_household = json.loads(house_row[0]) if house_row else None
            merged, known = resolve_profile(current['user_id'], main,
                HouseholdProfile.from_dict(existing_household) if existing_household else None)
            behavior = main.setdefault('behavior_profile', {})
            usage = behavior.setdefault('home_energy_usage', {})
            evidence = usage.setdefault('_evidence', {})
            now = datetime.now(timezone.utc).isoformat()
            for field in FIELDS:
                value = getattr(legacy, field)
                # Empty/false/zero in an explicit current field is a deliberate value.
                if field in usage or field in known or field not in legacy_sources or value in (None, '', []):
                    continue
                usage[field] = deepcopy(value)
                evidence[field] = {'source': 'legacy_account_recovery', 'status': 'unconfirmed',
                    'value': deepcopy(value), 'recovered_at': now,
                    'source_environment': source.name, 'source_user_id': old['user_id']}
                report['changed_fields'].append(field)
            if not apply or not report['changed_fields']:
                db.rollback()
                return report
            # Backups include SQLite WAL state, not just the main file bytes.
            root = Path(backup_root) if backup_root else target.parent / '.dev-run' / 'profile-recovery'
            backup = root.resolve() / (datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:8])
            backup.mkdir(parents=True, exist_ok=False)
            for path in (profile_path, household_path):
                with _read_db(path) as original, sqlite3.connect(backup / path.name) as saved:
                    original.backup(saved)
            main['updated_at'] = now
            main['graph'] = SQLiteGraphStore(db).sync(current['user_id'], main)
            db.execute('UPDATE user_profiles SET profile_data=?,updated_at=? WHERE user_id=?',
                (json.dumps(main, ensure_ascii=False), now, current['user_id']))
            merged, _ = resolve_profile(current['user_id'], main, merged)
            merged.delegation_level = int(house_row[1]) if house_row else 1
            merged.intake_pending = not bool(merged.family_size and merged.appliances)
            db.execute('INSERT INTO household_target.household_profiles(user_id,profile_json,delegation_level,updated_at) '
                'VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET profile_json=excluded.profile_json,updated_at=excluded.updated_at',
                (current['user_id'], json.dumps(merged.to_dict(), ensure_ascii=False), merged.delegation_level, now))
            db.commit()
            report.update(applied=True, backup_directory=str(backup))
            return report
        except Exception:
            db.rollback()
            raise
