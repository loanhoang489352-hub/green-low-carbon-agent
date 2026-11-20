"""Owned, bounded comparisons of acquisitions; never a complete plan diff."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import re
import sqlite3


_RUN_STATUSES = {'running', 'done', 'partial', 'waiting_user', 'failed', 'cancelled', 'conflicted', 'interrupted'}
_SCOPE = 'acquired_public_observations_not_plan_versions'


def _summary(run_id, status, rows):
    bindings = {(row['task_id'], row['task_version']) for row in rows}
    binding = next(iter(bindings)) if len(bindings) == 1 else (None, None)
    return {'run_id': run_id, 'run_status': status, 'observation_count': len(rows),
            'binding_status': 'known' if len(bindings) == 1 else 'not_observed' if not bindings else 'mixed_task_bindings',
            'task_id': binding[0], 'task_version': binding[1]}


def _compare(left, right, records):
    from .observations import canonical
    if 'mixed_task_bindings' in (left['binding_status'], right['binding_status']):
        status = 'mixed_task_bindings'
    elif 'not_observed' in (left['binding_status'], right['binding_status']):
        status = 'insufficient_observations'
    elif left['task_id'] != right['task_id']:
        status = 'different_tasks'
    else:
        status = 'same_task'
    entries = []
    if status in ('same_task', 'insufficient_observations'):
        sides = [{(row['kind'], row['day'], row['position']): row for row in records[side['run_id']]}
                 for side in (left, right)]
        keys = sorted(set(sides[0]) | set(sides[1]), key=lambda key: (key[1], key[2], key[0]))
        for kind, day, position in keys:
            a, b = (side.get((kind, day, position)) for side in sides)
            both = a is not None and b is not None
            equal_input = a['input_signature'] == b['input_signature'] if both else None
            entries.append({'kind': kind, 'day': day, 'position': position,
                'relation': 'both_observed' if both else 'only_left_observed' if a is not None else 'only_right_observed',
                'input_relation': ('same_inputs' if equal_input else 'different_inputs') if both else 'not_comparable',
                'input_signature_equal': equal_input,
                'payload_equal': canonical(a['payload']) == canonical(b['payload']) if both else None,
                'left': deepcopy(a) if a is not None else 'not_observed',
                'right': deepcopy(b) if b is not None else 'not_observed'})
    return {'schema_version': 1, 'scope': _SCOPE, 'comparison_status': status,
            'left': left, 'right': right,
            'task_version_equal': left['task_version'] == right['task_version'] if status == 'same_task' else None,
            'equality_scope': 'serialized_public_observation_including_source_time', 'entries': entries}


def read_comparison(path, user_id, conversation_id, left_run_id, right_run_id):
    from .observations import decode_observation, MAX_RECORDS, MAX_RECORD_BYTES, MAX_RUN_BYTES
    from agent.run_journal import RunJournalUnavailable
    if any(not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', value) is None
           for value in (left_run_id, right_run_id)):
        raise ValueError('invalid observation comparison run identity')
    path = Path(path)
    if not path.is_file():
        return None
    identities = list(dict.fromkeys((left_run_id, right_run_id)))
    placeholders = ','.join('?' for _ in identities)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('agent_runs','agent_run_observations')")}
            if 'agent_runs' not in tables:
                return None
            runs = {row['run_id']: row['status'] for row in conn.execute(
                'SELECT run_id,status FROM agent_runs WHERE user_id=? AND conversation_id=? AND run_id IN ('+placeholders+')',
                (str(user_id), str(conversation_id), *identities))}
            if len(runs) != len(identities):
                return None  # Do not reveal which side is owned or present.
            if any(status not in _RUN_STATUSES for status in runs.values()):
                raise ValueError('invalid stored run status')
            records, sizes = {identity: [] for identity in identities}, {identity: 0 for identity in identities}
            if 'agent_run_observations' in tables:
                # Reject oversized payloads without materializing them in Python.
                query = ('SELECT observation_id,run_id,task_id,task_version,kind,day,position,input_signature,'
                    'CASE WHEN length(CAST(payload_json AS BLOB))<=? THEN payload_json ELSE NULL END AS payload_json,'
                    'payload_sha256,length(CAST(payload_json AS BLOB)) AS payload_bytes '
                    'FROM agent_run_observations WHERE run_id IN ('+placeholders+') '
                    'LIMIT ?')
                for row in conn.execute(query, (MAX_RECORD_BYTES, *identities, MAX_RECORDS*len(identities)+1)):
                    identity = row['run_id']; size = row['payload_bytes']
                    if type(size) is not int or not 0 < size <= MAX_RECORD_BYTES:
                        raise ValueError('stored observation size limit')
                    sizes[identity] += size
                    if len(records[identity]) >= MAX_RECORDS or sizes[identity] > MAX_RUN_BYTES:
                        raise ValueError('stored run observation limit')
                    records[identity].append(decode_observation(dict(row)))
            left = _summary(left_run_id, runs[left_run_id], records[left_run_id])
            right = _summary(right_run_id, runs[right_run_id], records[right_run_id])
            return _compare(left, right, records)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError):
        raise RunJournalUnavailable() from None
