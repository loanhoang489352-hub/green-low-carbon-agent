"""Bounded static HTML publication for the 2026-12-01 connection UI repair."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from uuid import uuid4

import public_server as ctl


ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / '.dev-run' / 'connection-timeout-20261201'
TARGET = 'web/index.html'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def atomic_copy(source, target):
    temporary = target.with_name(target.name + '.' + uuid4().hex + '.tmp')
    try:
        with source.open('rb') as reader, temporary.open('xb') as writer:
            shutil.copyfileobj(reader, writer)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temporary, target)
    finally:
        if temporary.exists():
            temporary.unlink()


def files_match(root, manifest):
    return all((root / name).is_file() and sha(root / name) == digest
               for name, digest in manifest['files'].items())


def paths_and_state():
    record = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
    release = Path(record['release']).resolve()
    if release.parent != (ROOT / '.public-run' / 'releases').resolve():
        raise RuntimeError('unexpected managed release')
    state = ctl.status()
    if (state.get('release') != str(release) or state.get('status') != 'running'
            or not state.get('local_ready') or not state.get('public_url')
            or not all(ctl.identity_matches(state.get(name, {}))
                       for name in ('supervisor', 'server', 'tunnel'))):
        raise RuntimeError('managed runtime identity or readiness changed')
    return release, state


def prepare():
    release, state = paths_and_state()
    if STAGE.exists():
        raise RuntimeError('evidence already exists; preserve previous attempt')
    old = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))
    if TARGET not in old['files'] or not files_match(release, old):
        raise RuntimeError('old release manifest drift')
    candidate = ROOT / TARGET
    if not candidate.is_file() or sha(candidate) == old['files'][TARGET]:
        raise RuntimeError('candidate missing or unchanged')
    STAGE.mkdir(parents=True, exist_ok=False)
    shutil.copy2(release / TARGET, STAGE / 'before.html')
    shutil.copy2(candidate, STAGE / 'candidate.html')
    shutil.copy2(release / 'manifest.json', STAGE / 'before-manifest.json')
    new = dict(old)
    new['files'] = dict(old['files'])
    new['files'][TARGET] = sha(STAGE / 'candidate.html')
    (STAGE / 'candidate-manifest.json').write_text(
        json.dumps(new, ensure_ascii=False, indent=2), encoding='utf-8')
    frozen = {'release': str(release), 'run_id': state['run_id'],
              'identities': {name: state[name] for name in ('supervisor', 'server', 'tunnel')},
              'old_sha256': old['files'][TARGET], 'candidate_sha256': new['files'][TARGET],
              'file_count': len(old['files']), 'non_target_count': len(old['files']) - 1}
    (STAGE / 'record.json').write_text(json.dumps(frozen, ensure_ascii=False, indent=2), encoding='utf-8')
    return frozen


def apply(rollback=False):
    frozen = json.loads((STAGE / 'record.json').read_text(encoding='utf-8'))
    release, state = paths_and_state()
    if str(release) != frozen['release'] or state['run_id'] != frozen['run_id'] or any(
            state[name] != frozen['identities'][name]
            for name in ('supervisor', 'server', 'tunnel')):
        raise RuntimeError('managed identity changed since prepare')
    old = json.loads((STAGE / 'before-manifest.json').read_text(encoding='utf-8'))
    new = json.loads((STAGE / 'candidate-manifest.json').read_text(encoding='utf-8'))
    expected = new if rollback else old
    target = old if rollback else new
    if not files_match(release, expected):
        raise RuntimeError('release drift before publication')
    if any(old['files'][name] != new['files'][name] for name in old['files'] if name != TARGET):
        raise RuntimeError('non-target manifest changed')
    source = STAGE / ('before.html' if rollback else 'candidate.html')
    manifest_source = STAGE / ('before-manifest.json' if rollback else 'candidate-manifest.json')
    try:
        atomic_copy(source, release / TARGET)
        atomic_copy(manifest_source, release / 'manifest.json')
        if not files_match(release, target):
            raise RuntimeError('publication hash mismatch')
    except Exception:
        atomic_copy(STAGE / ('candidate.html' if rollback else 'before.html'), release / TARGET)
        atomic_copy(STAGE / ('candidate-manifest.json' if rollback else 'before-manifest.json'), release / 'manifest.json')
        raise
    return {'status': 'rolled_back' if rollback else 'installed_static',
            'target_sha256': target['files'][TARGET], 'non_target_unchanged': len(target['files']) - 1,
            'run_id': state['run_id']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('prepare', 'apply', 'rollback'))
    args = parser.parse_args()
    print(json.dumps(prepare() if args.action == 'prepare' else apply(args.action == 'rollback'),
                     ensure_ascii=False))
