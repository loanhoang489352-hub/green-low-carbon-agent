"""Strict locators; reading their target still requires owned snapshot validation."""
import re

_BINDING = ('snapshot_id', 'run_id', 'task_id', 'task_version', 'state_revision', 'payload_sha256')
_FIXED = {'schema_version': 1, 'scope': 'public_journey_snapshot_reference_only',
          'stage': 'state_committed', 'response_delivery': 'unknown'}


def normalize_reference(value):
    if not isinstance(value, dict) or set(value) != set(_BINDING) | set(_FIXED):
        raise ValueError('invalid public plan reference fields')
    if (type(value['schema_version']) is not int or any(value[key] != expected for key, expected in _FIXED.items())
            or any(not isinstance(value[key], str) or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value[key]) is None
                   for key in ('run_id', 'task_id'))
            or value['snapshot_id'] != value['run_id'] + ':travel:final_public'
            or any(type(value[key]) is not int or value[key] < 1 for key in ('task_version', 'state_revision'))
            or not isinstance(value['payload_sha256'], str) or re.fullmatch(r'[a-f0-9]{64}', value['payload_sha256']) is None):
        raise ValueError('invalid public plan reference binding')
    return {**_FIXED, **{key: value[key] for key in _BINDING}}


def reference_from_snapshot(snapshot):
    return normalize_reference({**_FIXED, **{key: snapshot[key] for key in _BINDING}})


def optional_reference(value):
    try:
        return normalize_reference(value)
    except (ValueError, TypeError, KeyError):
        return None
