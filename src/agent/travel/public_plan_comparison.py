"""Owned comparisons of immutable public snapshots, aligned by day and position."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3

from .observations import canonical
from .public_plan import _id, _RUN_STATUSES, MAX_PLAN_BYTES, read_snapshot_in_transaction

MAX_COMPARISON_BYTES = 6 * MAX_PLAN_BYTES
_HEADERS = ('duration_days', 'proposal_format', 'availability', 'coverage', 'missing_fields')
_DAY_FIELDS = ('day_observed_at', 'unresolved', 'unloaded_place_count', 'unloaded_leg_count')


def _public_day(day):
    result = deepcopy(day)
    for items in (result['places'], result['legs']):
        for item in items:
            item.pop('acquisition_ids')
    return result


def _public_payload(payload):
    return {key: deepcopy(payload[key]) for key in _HEADERS} | {
        'days': [_public_day(day) for day in payload['days']]}


def _summary(run_id, status, snapshot):
    if snapshot is None:
        return {'run_id': run_id, 'run_status': status, 'snapshot_status': 'not_committed',
                'snapshot_id': None, 'task_id': None, 'task_version': None, 'state_revision': None,
                'payload_sha256': None, 'stage': None, 'response_delivery': 'unknown'}
    return {key: snapshot[key] for key in ('run_id', 'run_status', 'snapshot_id', 'task_id',
        'task_version', 'state_revision', 'payload_sha256', 'stage', 'response_delivery')} | {
        'snapshot_status': 'available'}


def _relation(left, right):
    return 'both_public_entries' if left is not None and right is not None else (
        'only_left_public_entry' if left is not None else 'only_right_public_entry')


def _slots(left, right, kind):
    a = {item['position']: item for item in left[kind]} if left else {}
    b = {item['position']: item for item in right[kind]} if right else {}
    result = []
    for position in sorted(a.keys() | b.keys()):
        x, y = a.get(position), b.get(position)
        values = [{key: value for key, value in item.items() if key != 'acquisition_ids'}
                  if item is not None else None for item in (x, y)]
        result.append({'position': position, 'relation': _relation(x, y),
            'public_equal': canonical(values[0]) == canonical(values[1]) if x is not None and y is not None else None,
            'left': deepcopy(x), 'right': deepcopy(y)})
    return result


def _compare(left, right, snapshots):
    a, b = (snapshots[side['run_id']] for side in (left, right))
    status = ('missing_final_snapshot' if a is None or b is None else
              'different_tasks' if a['task_id'] != b['task_id'] else 'same_task')
    result = {'schema_version': 1, 'scope': 'final_public_snapshot_versions_not_full_plan',
        'alignment': 'day_and_position_not_poi_identity', 'comparison_status': status,
        'missing_snapshot_semantics': 'final_public_snapshot_unavailable_not_absence_of_state',
        'left': left, 'right': right, 'task_version_equal': None, 'public_projection_equal': None,
        'equality_scope': 'canonical_public_values_including_original_source_time_excluding_acquisition_ids',
        'headers': [], 'days': [], 'acquisitions': {
            'scope': 'current_run_task_version_references_not_freshness',
            'left': None, 'right': None, 'literal_reference_equality': None}}
    if status != 'same_task':
        return result
    x, y = a['payload'], b['payload']
    result['task_version_equal'] = a['task_version'] == b['task_version']
    result['public_projection_equal'] = canonical(_public_payload(x)) == canonical(_public_payload(y))
    result['headers'] = [{'field': key, 'left': deepcopy(x[key]), 'right': deepcopy(y[key]),
                          'equal': canonical(x[key]) == canonical(y[key])} for key in _HEADERS]
    refs = x['acquisitions_for_task_version'], y['acquisitions_for_task_version']
    result['acquisitions'].update(left=deepcopy(refs[0]), right=deepcopy(refs[1]),
        literal_reference_equality=canonical(refs[0]) == canonical(refs[1]))
    days = [{day['day']: day for day in payload['days']} for payload in (x, y)]
    for number in sorted(days[0].keys() | days[1].keys()):
        p, q = (side.get(number) for side in days)
        metadata = [{key: deepcopy(day[key]) for key in _DAY_FIELDS} if day is not None else None
                    for day in (p, q)]
        both = p is not None and q is not None
        result['days'].append({'day': number, 'relation': _relation(p, q),
            'public_equal': canonical(_public_day(p)) == canonical(_public_day(q)) if both else None,
            'metadata': {'left': metadata[0], 'right': metadata[1],
                         'equal': canonical(metadata[0]) == canonical(metadata[1]) if both else None},
            'places': _slots(p, q, 'places'), 'legs': _slots(p, q, 'legs')})
    if len(canonical(result).encode('utf-8')) > MAX_COMPARISON_BYTES:
        raise ValueError('public comparison size limit')
    return result


def read_comparison(path, user_id, conversation_id, left_run_id, right_run_id):
    from agent.run_journal import RunJournalUnavailable
    _id(left_run_id); _id(right_run_id)
    path = Path(path)
    if not path.is_file():
        return None
    identities = list(dict.fromkeys((left_run_id, right_run_id)))
    placeholders = ','.join('?' for _ in identities)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA query_only=ON'); conn.execute('BEGIN')
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('agent_runs','agent_public_plan_snapshots')")}
            if 'agent_runs' not in tables:
                return None
            runs = {row['run_id']: row['status'] for row in conn.execute(
                'SELECT run_id,status FROM agent_runs WHERE user_id=? AND conversation_id=? AND run_id IN ('+placeholders+')',
                (str(user_id), str(conversation_id), *identities))}
            if len(runs) != len(identities):
                return None
            if any(status not in _RUN_STATUSES for status in runs.values()):
                raise ValueError('invalid stored run status')
            snapshots = {identity: read_snapshot_in_transaction(conn, identity, runs[identity])
                         if 'agent_public_plan_snapshots' in tables else None for identity in identities}
            left = _summary(left_run_id, runs[left_run_id], snapshots[left_run_id])
            right = _summary(right_run_id, runs[right_run_id], snapshots[right_run_id])
            return _compare(left, right, snapshots)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError, AttributeError):
        raise RunJournalUnavailable() from None
