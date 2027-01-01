"""Side-effect-free admission checks for the public skill shelf.

Repository research skills remain available to developers but are not products.
The admission list is intentionally narrow and must be updated with independent
tests and an operations record before a new package appears in the product UI.
"""
from __future__ import annotations

from pathlib import Path
import hashlib
import json
import re

from .manifest import ManifestError, SkillManifest, compute_checksum
from .safety import scan_package, unauthorized


PUBLIC_LOCAL_SKILLS = frozenset({'low-carbon-travel'})
SYSTEM_GUIDES = frozenset({'skill-creator'})
SKILL_CREATOR_SHA256 = '6656e54755638e8efcf275a472b9672eaa8a9a1b9e59dc210e275b03b59e1e66'
SKILL_CREATOR_SOURCE_SHA256 = 'b81c83fc8e3ce4411e6267da0bd6deccd597be12a0d0e88f9784feb52c1486c3'


def assess_local_package(pkg_dir: Path, *, system: bool = False, check_review: bool = True) -> list[str]:
    """Return deterministic rejection codes without importing package Python."""
    pkg_dir = Path(pkg_dir)
    allowed = SYSTEM_GUIDES if system else PUBLIC_LOCAL_SKILLS
    problems = []
    if pkg_dir.name not in allowed:
        problems.append('not_curated_for_product')
    if not (pkg_dir / 'SKILL.md').is_file():
        problems.append('missing_skill_instructions')
    try:
        manifest = SkillManifest.from_dir(pkg_dir)
    except (ManifestError, OSError, UnicodeError):
        return problems + ['invalid_manifest']
    if manifest.name != pkg_dir.name:
        problems.append('name_mismatch')
    if manifest.validate():
        problems.append('invalid_manifest')
    if system:
        if (pkg_dir / 'skill.py').exists():
            problems.append('system_guide_must_be_read_only')
        try:
            if hashlib.sha256((pkg_dir / 'SKILL.md').read_bytes()).hexdigest() != SKILL_CREATOR_SHA256:
                problems.append('system_source_drift')
        except OSError:
            problems.append('system_source_drift')
        if pkg_dir.name == 'skill-creator':
            try:
                source_bytes = (pkg_dir / 'source.json').read_bytes()
                if hashlib.sha256(source_bytes).hexdigest() != SKILL_CREATOR_SOURCE_SHA256:
                    problems.append('system_source_drift')
                else:
                    source = json.loads(source_bytes)
                    for name, digest in source['files'].items():
                        if hashlib.sha256((pkg_dir / name).read_bytes()).hexdigest() != digest:
                            problems.append('system_source_drift')
                            break
            except (OSError, KeyError, ValueError, TypeError):
                problems.append('system_source_drift')
    else:
        if not manifest.entry or not (pkg_dir / manifest.entry).is_file():
            problems.append('missing_runtime_entry')
        else:
            violations = unauthorized(scan_package(pkg_dir), manifest.permissions)
            if violations:
                problems.append('undeclared_permission')
        if check_review and pkg_dir.name in PUBLIC_LOCAL_SKILLS:
            try:
                from paths import PROJECT_ROOT
                reviews = json.loads((PROJECT_ROOT / 'config' / 'skill_market_local_reviewed.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                reviews = {}
            if not isinstance(reviews, dict) or reviews.get(pkg_dir.name) != compute_checksum(pkg_dir):
                problems.append('unreviewed_revision')
    return problems


def reviewed_remote(item, approved):
    """Remote metadata is only listed after a local, digest-bound review."""
    if not isinstance(item, dict) or not isinstance(approved, dict):
        return False
    name, version, digest = item.get('name'), item.get('version'), item.get('sha256')
    if not isinstance(name, str) or not isinstance(version, str) or not isinstance(digest, str):
        return False
    if not re.fullmatch(r'[a-z0-9_-]{1,64}', name) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        return False
    if not re.fullmatch(r'[0-9a-f]{64}', digest) or approved.get(name + '@' + version) != digest:
        return False
    return bool(item.get('description') and item.get('source'))
