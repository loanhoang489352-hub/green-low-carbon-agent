"""Read-only Agent Skills package validation; runtime market manifest is separate."""
from pathlib import Path
import re
import yaml

FIELDS = {'name', 'description', 'license', 'compatibility', 'metadata', 'allowed-tools'}
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')


def validate_package(directory):
    directory = Path(directory)
    path = directory / 'SKILL.md'
    errors = []
    if not path.is_file() or path.is_symlink():
        return ['SKILL.md is required and must be a regular file']
    if path.stat().st_size > 128 * 1024:
        return ['SKILL.md exceeds 128 KiB project preview limit']
    try:
        text = path.read_text(encoding='utf-8-sig')
        parts = text.split('---', 2)
        if len(parts) != 3 or parts[0].strip():
            return ['YAML frontmatter is required']
        data = yaml.safe_load(parts[1])
        if not isinstance(data, dict):
            return ['YAML frontmatter must be a mapping']
    except (OSError, UnicodeError, yaml.YAMLError):
        return ['SKILL.md must be valid UTF-8 and YAML']
    name = data.get('name')
    if not isinstance(name, str) or len(name) > 64 or not NAME.fullmatch(name) or name != directory.name:
        errors.append('name must match the lowercase-hyphen package directory (1-64 chars)')
    description = data.get('description')
    if not isinstance(description, str) or not 1 <= len(description.strip()) <= 1024:
        errors.append('description must be text (1-1024 chars)')
    if set(data) - FIELDS:
        errors.append('nonstandard frontmatter fields: ' + ', '.join(sorted(set(data) - FIELDS)))
    if 'metadata' in data and (not isinstance(data['metadata'], dict) or
            any(not isinstance(k, str) or not isinstance(v, str) for k, v in data['metadata'].items())):
        errors.append('metadata must map string keys to string values')
    for field in ('license', 'compatibility', 'allowed-tools'):
        if field in data and not isinstance(data[field], str):
            errors.append(field + ' must be text')
    if isinstance(data.get('compatibility'), str) and not 1 <= len(data['compatibility']) <= 500:
        errors.append('compatibility must be 1-500 chars')
    if not parts[2].strip():
        errors.append('skill instructions are required')
    return errors
