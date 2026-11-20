"""Public runtime/version metadata only; no package imports or install locations."""
import hashlib
from importlib import metadata
import json
import re
import sqlite3
import struct
import sys


class RuntimeBindingInvalid(ValueError):
    def __init__(self):
        super().__init__('invalid_runtime_binding')


def _text(value, pattern):
    if type(value) is not str or re.fullmatch(pattern, value) is None:
        raise RuntimeBindingInvalid()
    return value


def runtime_snapshot():
    """Version identity, not installed-code integrity or a full environment lock."""
    try:
        version = sys.version_info
        numbers = [version.major, version.minor, version.micro, version.serial]
        if any(type(n) is not int or not 0 <= n <= 100000 for n in numbers):
            raise RuntimeBindingInvalid()
        level = _text(version.releaselevel, r'alpha|beta|candidate|final')
        bits = struct.calcsize('P') * 8
        if bits not in (32, 64):
            raise RuntimeBindingInvalid()
        interpreter = {
            'implementation': _text(sys.implementation.name, r'[a-z][a-z0-9_]{0,63}'),
            'cache_tag': _text(sys.implementation.cache_tag, r'[A-Za-z0-9_-]{1,100}'),
            'version': [*numbers[:3], level, numbers[3]],
            'platform': _text(sys.platform, r'[a-z][a-z0-9_-]{0,63}'),
            'pointer_bits': bits,
            'sqlite_version': _text(sqlite3.sqlite_version, r'[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}'),
        }
        packages = {}
        for count, distribution in enumerate(metadata.distributions(), 1):
            if count > 4096:
                raise RuntimeBindingInvalid()
            name = _text(distribution.metadata['Name'], r'[A-Za-z0-9][A-Za-z0-9._-]{0,199}')
            name = re.sub(r'[-_.]+', '-', name).lower()
            value = _text(distribution.version, r'[A-Za-z0-9][A-Za-z0-9.!+_-]{0,199}')
            if name in packages:
                raise RuntimeBindingInvalid()
            packages[name] = value
        return {'schema_version': 1, 'scope': 'python_runtime_and_installed_distribution_versions',
                'interpreter': interpreter, 'distributions': dict(sorted(packages.items()))}
    except Exception:
        raise RuntimeBindingInvalid() from None


def runtime_digest():
    value = json.dumps(runtime_snapshot(), ensure_ascii=False, sort_keys=True,
                       separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(value.encode('utf-8')).hexdigest()
