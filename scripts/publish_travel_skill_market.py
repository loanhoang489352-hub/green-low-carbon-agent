"""Bounded managed release for the 2026-12-06 travel and skill-market work.

Build from the active release, never the dirty workspace as a whole. Full
managed stop/start resets the exhausted app-restart allowance and retains the
same named public tunnel configuration. Rollback restores only target files.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4

import public_server as ctl

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / '.dev-run' / 'travel-skill-market-20261206'
CANDIDATE = STAGE / 'candidate'
BACKUP = STAGE / 'backup'
RECEIPT = STAGE / 'publication.json'
TARGETS = (
    'src/agent/core.py', 'src/skill_market/catalog.py', 'src/skill_market/files.py',
    'src/skill_market/quality.py', 'src/server/routers/skills.py',
    'web/index.html', 'web/skills.js',
    'config/skill_market_local_reviewed.json', 'config/skill_market_reviewed.json',
    'skills/.system/skill-creator/SKILL.md', 'skills/.system/skill-creator/source.json',
    'skills/.system/skill-creator/license.txt',
    'skills/.system/skill-creator/agents/openai.yaml',
    'skills/.system/skill-creator/references/openai_yaml.md',
    'skills/.system/skill-creator/scripts/generate_openai_yaml.py',
    'skills/.system/skill-creator/scripts/init_skill.py',
    'skills/.system/skill-creator/scripts/quick_validate.py',
    'scripts/audit_skill_market.py', 'scripts/skill_rsi.py',
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def active_release():
    record = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
    release = Path(record['release']).resolve()
    if release.parent != (ROOT / '.public-run' / 'releases').resolve():
        raise RuntimeError('unexpected release root')
    return release


def files(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in root.rglob('*')
            if p.is_file() and p.name != 'manifest.json' and '__pycache__' not in p.parts}


def manifest(root):
    return json.loads((root / 'manifest.json').read_text(encoding='utf-8'))['files']


def verify(root, expected):
    return all((root / name).is_file() and sha(root / name) == digest for name, digest in expected.items())


def atomic_copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + '.' + uuid4().hex + '.tmp')
    try:
        with open(source, 'rb') as reader, temp.open('xb') as writer:
            shutil.copyfileobj(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def write_manifest(root, expected):
    temp = root / ('manifest.' + uuid4().hex + '.tmp')
    try:
        temp.write_text(json.dumps({'created_at': datetime.now(timezone.utc).isoformat(),
                                    'files': expected}, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, root / 'manifest.json')
    finally:
        temp.unlink(missing_ok=True)


def build():
    release = active_release()
    old = manifest(release)
    if not verify(release, old):
        raise RuntimeError('active release manifest drift')
    if CANDIDATE.exists():
        raise RuntimeError('candidate already exists; preserve prior evidence')
    STAGE.mkdir(parents=True, exist_ok=True)
    shutil.copytree(release, CANDIDATE, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in TARGETS:
        source = ROOT / name
        if not source.is_file():
            raise RuntimeError('target source missing: ' + name)
        target = CANDIDATE / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    new = files(CANDIDATE)
    if any(new.get(name) != digest for name, digest in old.items() if name not in TARGETS):
        raise RuntimeError('non-target candidate drift')
    write_manifest(CANDIDATE, new)
    (STAGE / 'base.json').write_text(json.dumps({'release': str(release), 'old_manifest_sha256': sha(release / 'manifest.json'),
                                                'target_sha256': {name: new[name] for name in TARGETS}}, indent=2), encoding='utf-8')
    return {'candidate': str(CANDIDATE), 'old_count': len(old), 'new_count': len(new),
            'non_target_unchanged': len(old) - sum(name in old for name in TARGETS)}


def active_streams():
    path = ROOT / 'data-prod' / 'stream_runs.db'
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as db:
        return db.execute("SELECT count(*) FROM stream_runs WHERE status NOT IN "
                          "('done','failed','cancelled','interrupted','expired')").fetchone()[0]


def public_ready():
    try:
        result = subprocess.run(['curl.exe', '-L', '-sS', '-o', 'NUL', '-w', '%{http_code}',
                                 '--max-time', '15', 'https://greenagent.top/api/ready'],
                                capture_output=True, text=True, timeout=19, check=False)
        return result.returncode == 0 and result.stdout.strip() == '200'
    except (OSError, subprocess.TimeoutExpired):
        return False


def inspect(*, require_public=True):
    base = json.loads((STAGE / 'base.json').read_text(encoding='utf-8'))
    release = active_release()
    if str(release) != base['release'] or sha(release / 'manifest.json') != base['old_manifest_sha256']:
        raise RuntimeError('active release changed')
    old, new = manifest(release), manifest(CANDIDATE)
    if not verify(release, old) or not verify(CANDIDATE, new):
        raise RuntimeError('release or candidate hash drift')
    if set(new) != set(old) | (set(TARGETS) - set(old)):
        raise RuntimeError('candidate manifest scope changed')
    if any(new[name] != old[name] for name in old if name not in TARGETS):
        raise RuntimeError('non-target hash changed')
    if any(new.get(name) != base['target_sha256'][name] or sha(ROOT / name) != new[name] for name in TARGETS):
        raise RuntimeError('target workspace/candidate drift')
    state = ctl.status()
    if (state.get('status') != 'running' or state.get('release') != str(release)
            or not state.get('local_ready') or not state.get('public_url')
            or not all(ctl.identity_matches(state.get(key, {})) for key in ('supervisor', 'server', 'tunnel'))
            or active_streams()):
        raise RuntimeError('managed runtime or active streams changed')
    if require_public and not public_ready():
        raise RuntimeError('public readiness unavailable before release')
    return release, old, new, state


def backup_private_databases():
    sources = sorted((ROOT / 'data-prod').glob('*.db'))
    if len(sources) != 17:
        raise RuntimeError('private database count changed')
    folder = BACKUP / 'databases'
    folder.mkdir(parents=True, exist_ok=False)
    for source in sources:
        with sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True) as db:
            with sqlite3.connect(folder / source.name) as target:
                db.backup(target)
                if target.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise RuntimeError('private database backup failed')
    return len(sources)


def wait_stopped(old_id):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        state = ctl.status()
        if state.get('run_id') == old_id and not state.get('supervisor_alive') and not ctl.port_open():
            return
        time.sleep(.5)
    raise RuntimeError('owned runtime did not stop')


def wait_started(run_id):
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        state = ctl.status()
        if state.get('run_id') != run_id:
            raise RuntimeError('managed run ownership changed')
        if state.get('status') == 'running' and state.get('local_ready') and all(
                ctl.identity_matches(state.get(key, {})) for key in ('supervisor', 'server', 'tunnel')):
            for _ in range(3):
                if public_ready():
                    return state
                time.sleep(4)
        if state.get('status') in ('failed', 'stopped'):
            raise RuntimeError('managed run failed')
        time.sleep(1)
    raise RuntimeError('managed public readiness timed out')


def restore(release, old):
    for name in TARGETS:
        target = release / name
        source = BACKUP / 'files' / name
        if name in old:
            atomic_copy(source, target)
        elif target.is_file():
            target.unlink()
    atomic_copy(BACKUP / 'manifest.json', release / 'manifest.json')
    if not verify(release, old) or manifest(release) != old:
        raise RuntimeError('rollback source hash mismatch')


def apply():
    release, old, new, state = inspect()
    if BACKUP.exists() or RECEIPT.exists():
        raise RuntimeError('publication evidence already exists')
    (BACKUP / 'files').mkdir(parents=True)
    for name in TARGETS:
        if name in old:
            target = BACKUP / 'files' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(release / name, target)
    shutil.copy2(release / 'manifest.json', BACKUP / 'manifest.json')
    receipt = {'status': 'backing_up', 'old_run_id': state['run_id'], 'old_count': len(old),
               'new_count': len(new), 'target_sha256': {name: new[name] for name in TARGETS},
               'rollback_starts': 0}
    receipt['private_database_backups'] = backup_private_databases()
    RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    stopped = installed = False
    try:
        latest = ctl.status()
        if (latest.get('run_id') != state['run_id'] or any(latest.get(key) != state.get(key)
                for key in ('supervisor', 'server', 'tunnel')) or active_streams()
                or not verify(release, old)):
            raise RuntimeError('runtime changed during backup')
        ctl.stop()
        wait_stopped(state['run_id'])
        stopped = True
        for name in TARGETS:
            atomic_copy(CANDIDATE / name, release / name)
        write_manifest(release, new)
        installed = True
        if not verify(release, new) or manifest(release) != new:
            raise RuntimeError('installed release hash mismatch')
        started = ctl.start()
        observed = wait_started(started['run_id'])
        receipt.update(status='published', new_run_id=observed['run_id'],
                       non_target_unchanged=len(old) - sum(name in old for name in TARGETS))
    except Exception as error:
        receipt.update(status='failed', error_type=type(error).__name__, error=str(error))
        if stopped:
            try:
                now = ctl.status()
                if now.get('supervisor_alive'):
                    ctl.stop()
                    wait_stopped(now['run_id'])
                restore(release, old)
                receipt['sources_restored'] = True
                restarted = ctl.start()
                wait_started(restarted['run_id'])
                receipt.update(status='rolled_back', rollback_starts=1, rollback_run_id=restarted['run_id'])
            except Exception as rollback_error:
                receipt['rollback_error'] = str(rollback_error)
        raise
    finally:
        RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    return {key: receipt[key] for key in ('status', 'old_run_id', 'new_run_id', 'old_count', 'new_count',
                                          'non_target_unchanged', 'private_database_backups', 'rollback_starts')}


def rollback():
    if not RECEIPT.is_file():
        raise RuntimeError('no publication receipt')
    receipt = json.loads(RECEIPT.read_text(encoding='utf-8'))
    if receipt.get('status') != 'published':
        raise RuntimeError('publication is not active')
    release = active_release()
    if not verify(release, manifest(CANDIDATE)):
        raise RuntimeError('active candidate changed')
    state = ctl.status()
    if (state.get('run_id') != receipt['new_run_id'] or not state.get('local_ready') or active_streams()
            or not all(ctl.identity_matches(state.get(key, {})) for key in ('supervisor', 'server', 'tunnel'))):
        raise RuntimeError('runtime changed or active streams exist')
    ctl.stop()
    wait_stopped(state['run_id'])
    old = manifest_from_backup()
    restore(release, old)
    started = ctl.start()
    observed = wait_started(started['run_id'])
    receipt.update(status='manually_rolled_back', rollback_run_id=observed['run_id'], rollback_starts=1)
    RECEIPT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
    return {'status': receipt['status'], 'run_id': observed['run_id']}


def manifest_from_backup():
    return json.loads((BACKUP / 'manifest.json').read_text(encoding='utf-8'))['files']


if __name__ == '__main__':
    action = sys.argv[1] if len(sys.argv) == 2 else ''
    if action == 'build':
        result = build()
    elif action == 'preflight':
        release, old, new, state = inspect()
        result = {'status': 'preflight_passed', 'run_id': state['run_id'],
                  'old_count': len(old), 'new_count': len(new)}
    elif action == 'apply':
        result = apply()
    elif action == 'rollback':
        result = rollback()
    else:
        raise SystemExit('use build, preflight, apply or rollback')
    print(json.dumps(result, ensure_ascii=False))
