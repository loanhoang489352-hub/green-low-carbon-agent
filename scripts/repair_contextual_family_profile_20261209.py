"""One-account repair for a verified, context-bound household-count correction.

The run ID is supplied privately at invocation. No conversation text or account ID
is written to the receipt. `inspect` is read-only; `apply` backs up both DBs.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys


ROOT = Path(__file__).resolve().parents[1]


def ro(path: Path):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]


def inspect(data_dir: Path, run_id: str, expected_revision: str | None = None):
    from user_profile.conversation_facts import contextual_family_size

    with ro(data_dir / 'stream_runs.db') as conn:
        row = conn.execute(
            'SELECT user_id,conversation_id,request_json,created_at FROM stream_runs WHERE stream_id=?',
            (run_id,)).fetchone()
        if row is None:
            raise ValueError('target_run_missing')
        user_id, conversation_id, request_json, created_at = row
        message = json.loads(request_json or '{}').get('message')
        if not isinstance(message, str):
            raise ValueError('target_message_missing')
        later = conn.execute(
            'SELECT request_json FROM stream_runs WHERE user_id=? AND created_at>?',
            (user_id, created_at)).fetchall()
        for (payload,) in later:
            newer = str(json.loads(payload or '{}').get('message') or '')
            if (re.search(r'家庭|我家|家里|人数|口人', newer)
                    and re.search(r'\d|[一二三四五六七八九十两]', newer)):
                raise ValueError('newer_numeric_family_message_requires_review')
    with ro(data_dir / 'short_term.db') as conn:
        row = conn.execute(
            'SELECT payload FROM conversations WHERE conversation_id=?',
            (conversation_id,)).fetchone()
        if row is None:
            raise ValueError('owned_conversation_missing')
        messages = json.loads(row[0])
        matches = [i for i, item in enumerate(messages) if isinstance(item, dict)
                   and item.get('role') == 'user' and item.get('content') == message]
        if len(matches) != 1 or matches[0] == 0:
            raise ValueError('target_turn_not_unique')
        previous = messages[matches[0] - 1]
        if not isinstance(previous, dict) or previous.get('role') != 'assistant':
            raise ValueError('previous_assistant_question_missing')
        number = contextual_family_size(message, previous.get('content'))
        if number != 5:
            raise ValueError('target_answer_not_five')
    with ro(data_dir / 'user_profiles.db') as conn:
        row = conn.execute(
            'SELECT profile_data,updated_at FROM user_profiles WHERE user_id=?',
            (user_id,)).fetchone()
        if row is None:
            raise ValueError('canonical_profile_missing')
        main, revision = json.loads(row[0]), row[1]
    if expected_revision is not None and revision != expected_revision:
        raise ValueError('profile_revision_changed')
    usage = ((main.get('behavior_profile') or {}).get('home_energy_usage') or {})
    evidence = (usage.get('_evidence') or {}).get('family_size') or {}
    if (usage.get('family_size') != 6 or evidence.get('value') != 6
            or evidence.get('status', 'confirmed') != 'confirmed'
            or evidence.get('source') not in ('chat_explicit', 'user_form')):
        raise ValueError('canonical_family_precondition_changed')
    observed = datetime.fromtimestamp(float(created_at), timezone.utc)
    prior_time = datetime.fromisoformat(str(evidence.get('confirmed_at') or ''))
    if prior_time.tzinfo is None:
        prior_time = prior_time.replace(tzinfo=timezone.utc)
    if prior_time >= observed:
        raise ValueError('family_evidence_newer_than_target')
    with ro(data_dir / 'households.db') as conn:
        row = conn.execute(
            'SELECT profile_json FROM household_profiles WHERE user_id=?',
            (user_id,)).fetchone()
        if row is None or json.loads(row[0]).get('family_size') != 6:
            raise ValueError('household_snapshot_precondition_changed')
    return {'user_id': user_id, 'conversation_id': conversation_id,
            'message': message, 'observed_at': observed.isoformat(),
            'profile_revision': revision, 'run_digest': digest(run_id),
            'old_family_size': 6, 'new_family_size': number}


def backup(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with ro(src) as source, sqlite3.connect(dst) as target:
        source.backup(target)
    with sqlite3.connect(dst) as check:
        if check.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise RuntimeError('backup_quick_check_failed')


def apply(data_dir: Path, run_id: str, expected_revision: str):
    from agent.energy.household_store import load_profile
    from agent.energy.personalization import (
        remember_confirmed, refresh_household_snapshot, resolve_profile)
    from user_profile.user_profile import UserProfileManager

    target = inspect(data_dir, run_id, expected_revision)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backups = ROOT / '.dev-run' / 'profile-mining-20261209' / 'backfill-backups' / stamp
    for name in ('user_profiles.db', 'households.db'):
        backup(data_dir / name, backups / name)
    target = inspect(data_dir, run_id, expected_revision)
    manager = UserProfileManager(data_dir / 'user_profiles.db')
    profile, _ = resolve_profile(target['user_id'],
                                 manager.get_profile(target['user_id'], refresh=True),
                                 load_profile(target['user_id']))
    profile.family_size = target['new_family_size']
    if not remember_confirmed(
            manager, target['user_id'], profile,
            {'family_size': target['new_family_size']}, source='chat_explicit',
            source_text=target['message'], observed_at=target['observed_at']):
        raise RuntimeError('canonical_commit_failed')
    if not refresh_household_snapshot(
            manager, target['user_id'], expected_family_size=target['new_family_size']):
        raise RuntimeError('household_snapshot_refresh_failed_after_canonical_commit')
    current = manager.get_profile(target['user_id'], refresh=True)
    usage = ((current.get('behavior_profile') or {}).get('home_energy_usage') or {})
    family_node = (current.get('graph') or {}).get('nodes') or {}
    if (usage.get('family_size') != 5 or
            (current.get('basic_info') or {}).get('family_type') != '5+' or
            load_profile(target['user_id']).family_size != 5 or
            not family_node):
        raise RuntimeError('post_commit_verification_failed')
    receipt = {'status': 'repaired', 'run_digest': target['run_digest'],
               'old_family_size': 6, 'new_family_size': 5,
               'old_revision': expected_revision, 'new_revision': current.get('updated_at'),
               'backup_dir': str(backups.relative_to(ROOT)).replace('\\', '/')}
    receipt_path = ROOT / '.dev-run' / 'profile-mining-20261209' / 'backfill-receipt.json'
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('inspect', 'apply'))
    parser.add_argument('--data-dir', default='data-prod')
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--expected-revision')
    args = parser.parse_args()
    data_dir = (ROOT / args.data_dir).resolve()
    if data_dir != (ROOT / 'data-prod').resolve():
        raise SystemExit('Only the named production data directory is supported')
    if args.action == 'apply' and not args.expected_revision:
        raise SystemExit('apply requires --expected-revision')
    os.environ['DATA_DIR'] = str(data_dir)
    sys.path.insert(0, str(ROOT / 'src'))
    result = (inspect(data_dir, args.run_id, args.expected_revision)
              if args.action == 'inspect'
              else apply(data_dir, args.run_id, args.expected_revision))
    result.pop('user_id', None)
    result.pop('conversation_id', None)
    result.pop('message', None)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
