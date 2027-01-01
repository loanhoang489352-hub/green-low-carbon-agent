"""Publish only the AMap interface alias fix to the owned public instance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from uuid import uuid4

import public_server as ctl


ROOT = Path(__file__).resolve().parents[1]
TARGET = 'src/utils/amap_http.py'
BACKUP = ROOT / 'data-prod' / '.maintenance-backups' / 'location-interface-20261202'
RECEIPT = ROOT / '.dev-run' / 'location-interface-20261202' / 'publication.json'
SECOND_BACKUP = ROOT / 'data-prod' / '.maintenance-backups' / 'location-interface-20261203-attempt2'
SECOND_RECEIPT = ROOT / '.dev-run' / 'location-interface-20261202' / 'publication-attempt2.json'
FIRST_CANDIDATE_SHA = '4a13a2e9aeb3c8634ecefda7934ace6b11e7dacdb7d7b209d1fc8450b5dcc85f'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_bytes(data, target):
    temporary = target.with_name(target.name + '.' + uuid4().hex + '.tmp')
    try:
        with temporary.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def check_manifest(release, manifest):
    return all((release / name).is_file() and sha(release / name) == digest
               for name, digest in manifest['files'].items())


def active_streams():
    database = ROOT / 'data-prod' / 'stream_runs.db'
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        return conn.execute("SELECT count(*) FROM stream_runs WHERE status NOT IN "
                            "('done','failed','cancelled','interrupted','expired')").fetchone()[0]


def inspect():
    record = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
    release = Path(record['release']).resolve()
    if release.parent != (ROOT / '.public-run' / 'releases').resolve():
        raise RuntimeError('unexpected managed release')
    state = ctl.status()
    if (state.get('release') != str(release) or state.get('status') != 'running'
            or not state.get('local_ready') or not state.get('public_url')
            or not all(ctl.identity_matches(state.get(name, {}))
                       for name in ('supervisor', 'server', 'tunnel'))
            or active_streams()):
        raise RuntimeError('managed runtime identity, readiness or active stream changed')
    manifest = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))
    if TARGET not in manifest['files'] or not check_manifest(release, manifest):
        raise RuntimeError('release manifest drift')
    candidate = ROOT / TARGET
    if not candidate.is_file() or sha(candidate) == manifest['files'][TARGET]:
        raise RuntimeError('candidate missing or unchanged')
    env = (ROOT / '.env.prod').read_bytes()
    if len(re.findall(rb'(?m)^AMAP_INTERFACE_INDEX=17\r?$', env)) != 1 or re.search(
            rb'(?m)^AMAP_INTERFACE_ALIAS=', env):
        raise RuntimeError('production interface configuration drift')
    updated_env, count = re.subn(rb'(?m)^AMAP_INTERFACE_INDEX=17(?=\r?$)',
                                 b'AMAP_INTERFACE_ALIAS=WLAN', env)
    if count != 1:
        raise RuntimeError('production interface configuration cannot be updated')
    return release, state, manifest, updated_env


def backup_databases():
    sources = sorted((ROOT / 'data-prod').glob('*.db'))
    if len(sources) != 17:
        raise RuntimeError('unexpected production database count')
    directory = BACKUP / 'databases'
    directory.mkdir()
    for source in sources:
        with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as original:
            with sqlite3.connect(directory / source.name) as target:
                original.backup(target)
                if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise RuntimeError('database backup quick_check failed')
    return len(sources)


def apply():
    release, state, before, updated_env = inspect()
    if BACKUP.exists() or RECEIPT.exists():
        raise RuntimeError('publication backup or receipt already exists')
    BACKUP.mkdir(parents=True)
    shutil.copy2(release / TARGET, BACKUP / 'amap_http.py')
    shutil.copy2(release / 'manifest.json', BACKUP / 'manifest.json')
    shutil.copy2(ROOT / '.env.prod', BACKUP / 'env.prod')
    count = backup_databases()
    receipt = {'status': 'backed_up', 'run_id': state['run_id'], 'release': str(release),
               'old_sha256': before['files'][TARGET], 'candidate_sha256': sha(ROOT / TARGET),
               'file_count': len(before['files']), 'non_target_count': len(before['files']) - 1,
               'private_database_backups': count, 'rollback_starts': 0}
    RECEIPT.parent.mkdir(parents=True, exist_ok=True)
    RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    installed = False
    try:
        latest = ctl.status()
        if (latest.get('run_id') != state['run_id'] or active_streams()
                or any(latest.get(name) != state.get(name)
                       for name in ('supervisor', 'server', 'tunnel'))
                or not check_manifest(release, before)):
            raise RuntimeError('managed state or release changed during backup')
        after = dict(before)
        after['files'] = dict(before['files'])
        after['files'][TARGET] = receipt['candidate_sha256']
        installed = True
        atomic_bytes((ROOT / TARGET).read_bytes(), release / TARGET)
        atomic_bytes(updated_env, ROOT / '.env.prod')
        atomic_bytes(json.dumps(after, ensure_ascii=False, indent=2).encode('utf-8'),
                     release / 'manifest.json')
        if not check_manifest(release, after):
            raise RuntimeError('installed release hash mismatch')
        restarted = ctl.restart_app(timeout_seconds=150)
        observed = ctl.status()
        if (observed.get('run_id') != state['run_id'] or not observed.get('local_ready')
                or observed.get('supervisor') != state['supervisor']
                or observed.get('tunnel') != state['tunnel']
                or not check_manifest(release, after)):
            raise RuntimeError('post-restart managed verification failed')
        receipt.update(status='published', new_server=restarted['server'], rollback_starts=0)
    except Exception as error:
        receipt.update(status='failed', error_type=type(error).__name__, error=str(error))
        if installed:
            try:
                current = ctl.status()
                if (current.get('run_id') != state['run_id']
                        or current.get('supervisor') != state['supervisor']
                        or current.get('tunnel') != state['tunnel']):
                    raise RuntimeError('managed ownership changed; rollback deferred')
                atomic_bytes((BACKUP / 'amap_http.py').read_bytes(), release / TARGET)
                atomic_bytes((BACKUP / 'env.prod').read_bytes(), ROOT / '.env.prod')
                atomic_bytes((BACKUP / 'manifest.json').read_bytes(), release / 'manifest.json')
                if not check_manifest(release, before):
                    raise RuntimeError('rollback hash mismatch')
                receipt['sources_restored'] = True
                if current.get('local_ready'):
                    ctl.restart_app(timeout_seconds=150)
                    receipt['rollback_starts'] = 1
                receipt['status'] = 'rolled_back_sources_verified'
            except Exception as rollback_error:
                receipt['rollback_error'] = str(rollback_error)
        raise
    finally:
        RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({key: receipt.get(key) for key in
                          ('status', 'run_id', 'file_count', 'non_target_count',
                           'old_sha256', 'candidate_sha256', 'private_database_backups',
                           'rollback_starts', 'error_type')}, ensure_ascii=False))


def inspect_second():
    record = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
    release = Path(record['release']).resolve()
    if release.parent != (ROOT / '.public-run' / 'releases').resolve():
        raise RuntimeError('unexpected managed release')
    state = ctl.status()
    if (state.get('release') != str(release) or state.get('status') != 'running'
            or not state.get('local_ready') or not state.get('public_url')
            or not all(ctl.identity_matches(state.get(name, {}))
                       for name in ('supervisor', 'server', 'tunnel'))
            or active_streams()):
        raise RuntimeError('managed runtime changed or active stream exists')
    manifest = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))
    if (manifest['files'].get(TARGET) != FIRST_CANDIDATE_SHA
            or not check_manifest(release, manifest)
            or sha(ROOT / TARGET) == FIRST_CANDIDATE_SHA):
        raise RuntimeError('first candidate release or second candidate drift')
    env = (ROOT / '.env.prod').read_bytes()
    if (len(re.findall(rb'(?m)^AMAP_INTERFACE_ALIAS=WLAN\r?$', env)) != 1
            or re.search(rb'(?m)^AMAP_INTERFACE_INDEX=', env)):
        raise RuntimeError('production alias configuration drift')
    original = json.loads((BACKUP / 'manifest.json').read_text(encoding='utf-8'))
    if (set(original['files']) != set(manifest['files'])
            or any(original['files'][name] != manifest['files'][name]
                   for name in manifest['files'] if name != TARGET)):
        raise RuntimeError('initial rollback baseline drift')
    return release, state, manifest


def backup_second():
    sources = sorted((ROOT / 'data-prod').glob('*.db'))
    if len(sources) != 17:
        raise RuntimeError('unexpected production database count')
    directory = SECOND_BACKUP / 'databases'
    directory.mkdir(parents=True)
    for source in sources:
        with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as original:
            with sqlite3.connect(directory / source.name) as target:
                original.backup(target)
                if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise RuntimeError('database backup quick_check failed')
    return len(sources)


def restore_original(release, run_id, supervisor, tunnel):
    current = ctl.status()
    if (current.get('run_id') != run_id or current.get('supervisor') != supervisor
            or current.get('tunnel') != tunnel):
        raise RuntimeError('managed ownership changed; original restoration deferred')
    original = json.loads((BACKUP / 'manifest.json').read_text(encoding='utf-8'))
    atomic_bytes((BACKUP / 'amap_http.py').read_bytes(), release / TARGET)
    atomic_bytes((BACKUP / 'env.prod').read_bytes(), ROOT / '.env.prod')
    atomic_bytes((BACKUP / 'manifest.json').read_bytes(), release / 'manifest.json')
    if not check_manifest(release, original):
        raise RuntimeError('original release restoration hash mismatch')
    if current.get('local_ready'):
        ctl.restart_app(timeout_seconds=150)
    return {'status': 'original_restored', 'run_id': run_id,
            'manifest_count': len(original['files'])}


def apply_second():
    release, state, before = inspect_second()
    if SECOND_BACKUP.exists() or SECOND_RECEIPT.exists():
        raise RuntimeError('second publication evidence already exists')
    SECOND_BACKUP.mkdir(parents=True)
    shutil.copy2(release / TARGET, SECOND_BACKUP / 'amap_http.py')
    shutil.copy2(release / 'manifest.json', SECOND_BACKUP / 'manifest.json')
    receipt = {'status': 'backing_up', 'run_id': state['run_id'],
               'old_sha256': FIRST_CANDIDATE_SHA, 'candidate_sha256': sha(ROOT / TARGET),
               'file_count': len(before['files']), 'non_target_count': len(before['files']) - 1,
               'rollback_starts': 0}
    receipt['private_database_backups'] = backup_second()
    SECOND_RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    installed = False
    try:
        latest = ctl.status()
        if (latest.get('run_id') != state['run_id'] or active_streams()
                or any(latest.get(name) != state.get(name)
                       for name in ('supervisor', 'server', 'tunnel'))
                or not check_manifest(release, before)):
            raise RuntimeError('managed state or release changed during second backup')
        after = dict(before)
        after['files'] = dict(before['files'])
        after['files'][TARGET] = receipt['candidate_sha256']
        installed = True
        atomic_bytes((ROOT / TARGET).read_bytes(), release / TARGET)
        atomic_bytes(json.dumps(after, ensure_ascii=False, indent=2).encode('utf-8'),
                     release / 'manifest.json')
        if not check_manifest(release, after):
            raise RuntimeError('second installed release hash mismatch')
        ctl.restart_app(timeout_seconds=150)
        observed = ctl.status()
        if (observed.get('run_id') != state['run_id'] or not observed.get('local_ready')
                or observed.get('supervisor') != state['supervisor']
                or observed.get('tunnel') != state['tunnel']
                or not check_manifest(release, after)):
            raise RuntimeError('post-second-restart verification failed')
        receipt['status'] = 'published_pending_location_probe'
    except Exception as error:
        receipt.update(status='failed', error_type=type(error).__name__, error=str(error))
        if installed:
            try:
                restore_original(release, state['run_id'], state['supervisor'], state['tunnel'])
                receipt.update(status='original_restored', rollback_starts=1)
            except Exception as rollback_error:
                receipt['rollback_error'] = str(rollback_error)
        raise
    finally:
        SECOND_RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({key: receipt.get(key) for key in
                          ('status', 'run_id', 'file_count', 'non_target_count',
                           'old_sha256', 'candidate_sha256', 'private_database_backups',
                           'rollback_starts', 'error_type')}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('preflight', 'apply', 'preflight-second',
                                           'apply-second', 'rollback-original'))
    args = parser.parse_args()
    if args.action == 'preflight':
        release, state, manifest, _ = inspect()
        print(json.dumps({'status': 'preflight_passed', 'release': str(release),
                          'run_id': state['run_id'], 'file_count': len(manifest['files']),
                          'non_target_count': len(manifest['files']) - 1,
                          'old_sha256': manifest['files'][TARGET],
                          'candidate_sha256': sha(ROOT / TARGET)}, ensure_ascii=False))
    elif args.action == 'apply':
        apply()
    elif args.action == 'preflight-second':
        release, state, manifest = inspect_second()
        print(json.dumps({'status': 'second_preflight_passed', 'release': str(release),
                          'run_id': state['run_id'], 'file_count': len(manifest['files']),
                          'non_target_count': len(manifest['files']) - 1,
                          'old_sha256': FIRST_CANDIDATE_SHA,
                          'candidate_sha256': sha(ROOT / TARGET)}, ensure_ascii=False))
    elif args.action == 'apply-second':
        apply_second()
    else:
        record = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
        release = Path(record['release']).resolve()
        state = ctl.status()
        manifest = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))
        if (release.parent != (ROOT / '.public-run' / 'releases').resolve()
                or state.get('release') != str(release) or state.get('status') != 'running'
                or not state.get('local_ready') or active_streams()
                or manifest['files'].get(TARGET) != sha(ROOT / TARGET)
                or not check_manifest(release, manifest)):
            raise RuntimeError('second release or managed runtime drift before rollback')
        print(json.dumps(restore_original(release, state['run_id'], state['supervisor'],
                                          state['tunnel']), ensure_ascii=False))
