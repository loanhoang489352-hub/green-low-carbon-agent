"""Install the bounded travel candidate into a stopped managed release.

Only the five declared product files and their manifest can change. Private
SQLite backups stay in data-prod. On a failed managed start, restore sources
before trying one old-version start. Never stop an unowned process.
"""
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
from uuid import uuid4

import public_server as ctl
from build_travel_candidate import ROOT, TARGETS


STAGE = ROOT / '.dev-run' / 'travel-plan-evolution-20261130'
CANDIDATE = STAGE / 'candidate-v2'
EVIDENCE = STAGE / 'publication'
PRIVATE_BACKUP = ROOT / 'data-prod' / '.maintenance-backups' / 'travel-plan-evolution-20261130'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + '.' + uuid4().hex + '.tmp')
    try:
        with source.open('rb') as reader, temp.open('xb') as writer:
            shutil.copyfileobj(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temp, target)
    finally:
        if temp.exists():
            temp.unlink()


def check_manifest(root, expected):
    return all((root / name).is_file() and digest(root / name) == sha
               for name, sha in expected.items())


def await_ready(run_id, limit=210):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        state = ctl.status()
        if state.get('run_id') != run_id:
            raise RuntimeError('managed run ownership changed')
        if state.get('status') == 'running' and state.get('local_ready'):
            if not all(ctl.identity_matches(state.get(name, {}))
                       for name in ('supervisor', 'server', 'tunnel')):
                raise RuntimeError('managed identities not verified')
            return state
        if state.get('status') in ('stopped', 'failed'):
            raise RuntimeError('managed start failed')
        time.sleep(1)
    raise RuntimeError('managed start did not become publicly ready')


def await_local_ready(run_id, limit=120):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        state = ctl.status()
        if state.get('run_id') != run_id:
            raise RuntimeError('rollback run ownership changed')
        if state.get('local_ready') and ctl.identity_matches(state.get('supervisor', {})):
            return state
        if state.get('status') in ('stopped', 'failed'):
            raise RuntimeError('rollback app failed to start')
        time.sleep(1)
    raise RuntimeError('rollback app not locally ready')


def private_backup():
    sources = sorted((ROOT / 'data-prod').glob('*.db'))
    if len(sources) != 17 or PRIVATE_BACKUP.exists():
        raise RuntimeError('private backup count or target changed')
    PRIVATE_BACKUP.mkdir(parents=True, exist_ok=False)
    for source in sources:
        with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as original:
            with sqlite3.connect(PRIVATE_BACKUP / source.name) as backup:
                original.backup(backup)
                if backup.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise RuntimeError('database backup failed quick_check')
    return len(sources)


def active_streams():
    source = ROOT / 'data-prod' / 'stream_runs.db'
    with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as database:
        return database.execute("SELECT count(*) FROM stream_runs WHERE status NOT IN "
                                "('done','failed','cancelled','interrupted','expired')").fetchone()[0]


def main():
    global EVIDENCE, PRIVATE_BACKUP
    parser = argparse.ArgumentParser()
    parser.add_argument('--preflight', action='store_true', help='verify state and hashes without writing')
    parser.add_argument('--attempt', type=int, default=1)
    args = parser.parse_args()
    if args.attempt not in (1, 2):
        raise ValueError('only the documented first and second attempts are supported')
    if args.attempt == 2:
        EVIDENCE = STAGE / 'publication-attempt2'
        PRIVATE_BACKUP = ROOT / 'data-prod' / '.maintenance-backups' / 'travel-plan-evolution-20261130-attempt2'
    record = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
    release = Path(record['release']).resolve()
    if release.parent != (ROOT / '.public-run' / 'releases').resolve():
        raise RuntimeError('unexpected active release path')
    if EVIDENCE.exists():
        raise RuntimeError('publication evidence already exists')
    old_manifest = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))
    new_manifest = json.loads((CANDIDATE / 'manifest.json').read_text(encoding='utf-8'))
    old, new = old_manifest['files'], new_manifest['files']
    if (set(new) != set(old) | (set(TARGETS) - set(old))
            or any(new.get(name) != sha for name, sha in old.items() if name not in TARGETS)
            or not check_manifest(release, old)
            or not check_manifest(CANDIDATE, new)
            or any(digest(ROOT / name) != new[name] for name in TARGETS)):
        raise RuntimeError('candidate, workspace or release hash drift')
    state = ctl.status()
    running = (state.get('status') == 'running' and state.get('supervisor_alive')
               and state.get('local_ready') and bool(state.get('public_url')))
    stopped = (state.get('status') in ('stopped', 'failed')
               and not state.get('supervisor_alive') and not state.get('local_ready')
               and not ctl.port_open())
    if state.get('release') != str(release) or not (stopped or (args.attempt == 2 and running)):
        raise RuntimeError('managed runtime is not in a verified publishable state')
    if running and (active_streams() or not all(ctl.identity_matches(state.get(name, {}))
                                             for name in ('supervisor', 'server', 'tunnel'))):
        raise RuntimeError('active requests or managed identity mismatch')
    if args.preflight:
        print(json.dumps({'status': 'preflight_passed', 'release': str(release),
                          'runtime': 'running' if running else 'stopped',
                          'old_count': len(old), 'new_count': len(new),
                          'non_target_unchanged': len(old) - sum(name in old for name in TARGETS)},
                         ensure_ascii=False))
        return
    EVIDENCE.mkdir(parents=True, exist_ok=False)
    before = EVIDENCE / 'before'
    before.mkdir()
    for name in TARGETS:
        if name in old:
            destination = before / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(release / name, destination)
    shutil.copy2(release / 'manifest.json', before / 'manifest.json')
    receipt = {'utc': datetime.now(timezone.utc).isoformat(), 'release': str(release),
               'old_count': len(old), 'new_count': len(new), 'targets': list(TARGETS),
               'non_target_unchanged': len(old) - sum(name in old for name in TARGETS),
               'old_run': state.get('run_id'), 'status': 'backing_up'}
    (EVIDENCE / 'receipt.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    receipt['private_database_backups'] = private_backup()
    installed = False
    started_run = None
    stopped_by_us = False
    try:
        if running:
            latest = ctl.status()
            if (latest.get('run_id') != state.get('run_id') or active_streams()
                    or any(latest.get(name) != state.get(name)
                           for name in ('supervisor', 'server', 'tunnel'))):
                raise RuntimeError('managed runtime or requests changed during backup')
            ctl.stop()
            stopped_by_us = True
        if ctl.status().get('supervisor_alive') or ctl.port_open():
            raise RuntimeError('managed runtime changed before install')
        installed = True
        for name in TARGETS:
            atomic_copy(CANDIDATE / name, release / name)
        atomic_copy(CANDIDATE / 'manifest.json', release / 'manifest.json')
        if not check_manifest(release, new):
            raise RuntimeError('installed release hash mismatch')
        started = ctl.start()
        started_run = started.get('run_id')
        after = await_ready(started_run)
        if not check_manifest(release, new):
            raise RuntimeError('post-start release hash mismatch')
        receipt.update(status='published', new_run=started_run,
                       public_url=after.get('public_url'), local_ready=True,
                       rollback_starts=0)
    except Exception as error:
        receipt.update(status='failed', error_type=type(error).__name__, error=str(error))
        if installed:
            try:
                now = ctl.status()
                if now.get('supervisor_alive'):
                    if now.get('run_id') != started_run:
                        raise RuntimeError('different managed run owns release; rollback deferred')
                    ctl.stop()
                if ctl.status().get('supervisor_alive') or ctl.port_open():
                    raise RuntimeError('candidate still running; rollback deferred')
                for name in TARGETS:
                    target = release / name
                    if name in old:
                        atomic_copy(before / name, target)
                    elif target.is_file() and digest(target) == new[name]:
                        target.unlink()
                atomic_copy(before / 'manifest.json', release / 'manifest.json')
                if not check_manifest(release, old):
                    raise RuntimeError('rollback source hash mismatch')
                receipt['sources_restored'] = True
                restored = ctl.start()
                receipt.update(rollback_starts=1, restored_run=restored['run_id'])
                await_local_ready(restored['run_id'])
                receipt.update(status='rolled_back_local_verified', local_ready=True,
                               public_ready=ctl.status().get('status') == 'running')
            except Exception as rollback_error:
                receipt['rollback_error'] = str(rollback_error)
        elif stopped_by_us and not ctl.status().get('supervisor_alive') and not ctl.port_open():
            try:
                restored = ctl.start()
                await_local_ready(restored['run_id'])
                receipt.update(status='old_release_restarted_local_verified',
                               restored_run=restored['run_id'], local_ready=True)
            except Exception as restart_error:
                receipt['restart_error'] = str(restart_error)
        raise
    finally:
        (EVIDENCE / 'receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({key: receipt.get(key) for key in
                          ('status', 'new_run', 'restored_run', 'private_database_backups',
                           'non_target_unchanged', 'rollback_starts', 'error_type')}, ensure_ascii=False))


if __name__ == '__main__':
    main()
