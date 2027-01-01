"""Mirror knowledge Markdown into a dedicated Obsidian vault subtree.

The source repository owns only files recorded in its manifest. Manual vault
edits are never overwritten or removed. The sync is local and uses no model.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from threading import Lock

from paths import KNOWLEDGE_BASE_DIR, PROJECT_ROOT

log = logging.getLogger(__name__)
_lock = Lock()
_EXTENSIONS = frozenset({'.md', '.markdown', '.png', '.jpg', '.jpeg', '.webp', '.pdf', '.svg'})


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.green-agent-tmp')
    temporary.write_bytes(data)
    os.replace(temporary, path)


def sync_knowledge_vault(vault: str | Path, source: str | Path | list[Path] = KNOWLEDGE_BASE_DIR) -> dict:
    """Synchronize all readable knowledge documents without touching manual notes."""
    roots = [Path(item).resolve(strict=True) for item in (source if isinstance(source, list) else [source])]
    vault_root = Path(vault).resolve(strict=True)
    if not (vault_root / '.obsidian').is_dir():
        raise ValueError('target is not an Obsidian vault')
    target_root = vault_root / 'GreenAgent' / 'KnowledgeBase'
    if target_root.exists() and target_root.is_symlink():
        raise ValueError('target cannot be a symlink')
    manifest_path = target_root / '.green-agent-manifest.json'
    with _lock:
        old = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
        previous = old.get('files') if isinstance(old.get('files'), dict) else {}
        current = {}
        result = {'created': 0, 'updated': 0, 'unchanged': 0, 'removed': 0, 'conflicts': []}
        selected = {}
        for root in roots:
            for path in sorted(root.rglob('*')):
                if not path.is_file() or path.is_symlink() or path.suffix.lower() not in _EXTENSIONS:
                    continue
                rel = path.relative_to(root)
                if any(part.startswith('.') or part in ('__pycache__',) for part in rel.parts):
                    continue
                selected[rel.as_posix()] = path
        for name, path in sorted(selected.items()):
            rel = Path(name)
            dest = target_root / rel
            if any(parent.is_symlink() for parent in (dest, *dest.parents) if parent != vault_root and vault_root in parent.parents):
                result['conflicts'].append(name)
                continue
            data = path.read_bytes()
            digest = _digest(data)
            current[name] = digest
            if dest.exists():
                actual = _digest(dest.read_bytes())
                if actual == digest:
                    result['unchanged'] += 1
                    continue
                if actual != previous.get(name):
                    result['conflicts'].append(name)
                    continue
                result['updated'] += 1
            else:
                result['created'] += 1
            _atomic(dest, data)
        for name, digest in previous.items():
            if name in current:
                continue
            rel = Path(name)
            if rel.is_absolute() or '..' in rel.parts:
                continue
            dest = target_root / rel
            if dest.is_file() and not dest.is_symlink() and _digest(dest.read_bytes()) == digest:
                dest.unlink()
                result['removed'] += 1
            elif dest.exists():
                result['conflicts'].append(name)
        target_root.mkdir(parents=True, exist_ok=True)
        _atomic(manifest_path, json.dumps({'version': 1, 'files': current},
                                          ensure_ascii=False, indent=2).encode('utf-8'))
        return result


def sync_configured_knowledge_vault() -> dict:
    vault = os.environ.get('OBSIDIAN_VAULT_PATH', '').strip()
    if not vault:
        return {'status': 'not_configured'}
    if not Path(vault).is_dir():
        log.debug('knowledge_obsidian_vault_absent: path_not_found')
        return {'status': 'vault_not_found'}
    try:
        roots = [PROJECT_ROOT / 'knowledge_base', PROJECT_ROOT / 'data-prod' / 'knowledge_base']
        if KNOWLEDGE_BASE_DIR not in roots:
            roots.append(KNOWLEDGE_BASE_DIR)
        roots = [root for root in roots if root.is_dir()]
        return {'status': 'ok', **sync_knowledge_vault(vault, roots)}
    except Exception as error:
        log.warning('knowledge_obsidian_sync_failed: %s', type(error).__name__)
        return {'status': 'failed', 'error_type': type(error).__name__}
