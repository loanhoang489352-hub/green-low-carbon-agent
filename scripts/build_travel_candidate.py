"""Make an isolated release-baseline candidate for the 2026-11-30 repair.

Never reads production databases or changes the active release pointer.
"""
from datetime import datetime, timezone
import argparse
import hashlib
import json
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / '.dev-run' / 'travel-plan-evolution-20261130' / 'candidate'
TARGETS = (
    'src/agent/core.py',
    'src/agent/context_pack.py',
    'src/agent/travel/route_handler.py',
    'src/agent/travel/plan_check.py',
    'src/agent/experience.py',
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--revision', type=int, default=1)
    args = parser.parse_args()
    if not 1 <= args.revision <= 20:
        raise ValueError('revision must be 1..20')
    dest = DEST if args.revision == 1 else DEST.with_name(f'candidate-v{args.revision}')
    active = json.loads((ROOT / '.public-run' / 'release.json').read_text(encoding='utf-8'))
    release = Path(active['release']).resolve()
    if release.parent != (ROOT / '.public-run' / 'releases').resolve():
        raise RuntimeError('release path outside the managed runtime')
    original = json.loads((release / 'manifest.json').read_text(encoding='utf-8'))['files']
    if any(not (release / name).is_file() or digest(release / name) != sha
           for name, sha in original.items()):
        raise RuntimeError('active release manifest drift')
    if dest.exists():
        raise RuntimeError('candidate already exists; preserve the previous evidence')
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(release, dest, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name in TARGETS:
        source, target = ROOT / name, dest / name
        if not source.is_file() or (name not in original and target.exists()):
            raise RuntimeError('target source missing or collides with release')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    candidate = {str(path.relative_to(dest)).replace('\\', '/'): digest(path)
                 for path in dest.rglob('*') if path.is_file() and path.name != 'manifest.json'}
    if any(candidate.get(name) != sha for name, sha in original.items() if name not in TARGETS):
        raise RuntimeError('non-target candidate drift')
    manifest = {'created_at': datetime.now(timezone.utc).isoformat(), 'files': candidate}
    (dest / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'candidate': str(dest), 'base_release': str(release),
                      'targets': {name: candidate[name] for name in TARGETS},
                      'non_target_unchanged': sum(name not in TARGETS for name in original),
                      'file_count': len(candidate)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
