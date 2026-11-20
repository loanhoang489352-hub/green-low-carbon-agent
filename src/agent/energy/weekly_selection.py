"""Strict references to frozen weekly actions, separate from measurements and authority."""
from copy import deepcopy
import hashlib
import json
import re
import uuid

_REF_KEYS = {'schema_version', 'week_id', 'plan_id', 'instance_id', 'action_id',
             'selected_position', 'source_position', 'action_sha256', 'actions_sha256'}
_SELECTION_KEYS = {'schema_version', 'week_id', 'plan_id', 'source_action_count',
                   'actions_sha256', 'action_refs'}


def _identifier(value):
    if type(value) is not str or not 1 <= len(value) <= 256 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('行动引用身份无效')
    return value


def _hash(value):
    if type(value) is not str or re.fullmatch('[0-9a-f]{64}', value) is None:
        raise ValueError('行动引用摘要无效')
    return value


def _position(value, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ValueError('行动引用位置无效')
    return value


def _canonical(value, limit):
    try:
        payload = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError('冻结行动无法规范保存') from exc
    if len(payload) > limit:
        raise ValueError('冻结行动超过大小限制')
    return payload


def _digest(value, limit):
    return hashlib.sha256(_canonical(value, limit)).hexdigest()


def normalize_ref(value):
    if type(value) is not dict or set(value) != _REF_KEYS or type(value['schema_version']) is not int or value['schema_version'] != 1:
        raise ValueError('行动引用格式无效')
    if type(value['week_id']) is not str or re.fullmatch('week-[0-9a-f]{32}', value['week_id']) is None:
        raise ValueError('行动引用周身份无效')
    if type(value['instance_id']) is not str or re.fullmatch('action-[0-9a-f]{32}', value['instance_id']) is None:
        raise ValueError('行动实例身份无效')
    for key in ('plan_id', 'action_id'):
        _identifier(value[key])
    _position(value['selected_position'], 3)
    _position(value['source_position'], 10000)
    for key in ('action_sha256', 'actions_sha256'):
        _hash(value[key])
    return deepcopy(value)


def validate_selection(value, *, week_id, plan_id, actions):
    if type(value) is not dict or set(value) != _SELECTION_KEYS or type(value['schema_version']) is not int or value['schema_version'] != 1:
        raise ValueError('本周行动关联无效')
    _identifier(plan_id)
    if value['week_id'] != week_id or value['plan_id'] != plan_id:
        raise ValueError('本周行动关联身份不符')
    source_count = _position(value['source_action_count'], 10000)
    if type(actions) is not list or not 1 <= len(actions) <= 3:
        raise ValueError('冻结行动数量无效')
    expected_hash = _digest(actions, 384 * 1024)
    if _hash(value['actions_sha256']) != expected_hash:
        raise ValueError('本周行动内容不符')
    refs = value['action_refs']
    if type(refs) is not list or len(refs) != len(actions):
        raise ValueError('本周行动引用数量不符')
    instance_ids, action_ids, source_positions = set(), set(), set()
    for position, (raw, action) in enumerate(zip(refs, actions), 1):
        ref = normalize_ref(raw)
        if type(action) is not dict:
            raise ValueError('冻结行动格式无效')
        aid = _identifier(action.get('id'))
        if (ref['week_id'] != week_id or ref['plan_id'] != plan_id or ref['action_id'] != aid
                or ref['selected_position'] != position or ref['source_position'] > source_count
                or ref['actions_sha256'] != expected_hash or ref['action_sha256'] != _digest(action, 128 * 1024)
                or ref['instance_id'] in instance_ids or aid in action_ids or ref['source_position'] in source_positions):
            raise ValueError('本周行动引用与冻结内容不符')
        instance_ids.add(ref['instance_id']); action_ids.add(aid); source_positions.add(ref['source_position'])
    return deepcopy(value)


def build_selection(week_id, plan_id, actions, source_positions, source_action_count):
    actions_hash = _digest(actions, 384 * 1024)
    refs = [dict(schema_version=1, week_id=week_id, plan_id=plan_id,
        instance_id='action-' + uuid.uuid4().hex, action_id=action['id'],
        selected_position=index, source_position=source_position,
        action_sha256=_digest(action, 128 * 1024), actions_sha256=actions_hash)
        for index, (action, source_position) in enumerate(zip(actions, source_positions), 1)]
    value = dict(schema_version=1, week_id=week_id, plan_id=plan_id,
                 source_action_count=source_action_count, actions_sha256=actions_hash, action_refs=refs)
    return validate_selection(value, week_id=week_id, plan_id=plan_id, actions=actions)


def read_selection(snapshot, week_id):
    if 'weekly_selection' not in snapshot:
        return 'legacy', None
    try:
        value = validate_selection(snapshot['weekly_selection'], week_id=week_id,
                                   plan_id=snapshot['id'], actions=snapshot['actions'])
    except (ValueError, TypeError, KeyError, RecursionError):
        return 'invalid', None
    return 'linked', value


def ref_for_action(selection, action_id):
    return next((deepcopy(ref) for ref in selection['action_refs'] if ref['action_id'] == action_id), None) if selection else None


def project_feedback(entry, status, selection):
    result = {key: entry[key] for key in ('date', 'action_id', 'level', 'barrier')}
    result['reference_status'] = 'unlinked_legacy'
    if status == 'invalid':
        result['reference_status'] = 'invalid_selection'
    elif 'action_ref' in entry:
        result['reference_status'] = 'invalid_reference'
        try:
            ref = normalize_ref(entry['action_ref'])
        except (ValueError, TypeError, KeyError):
            return result
        if ref == ref_for_action(selection, result['action_id']) and entry.get('reference_origin') in ('client_reference', 'server_resolved'):
            result.update(action_ref=ref, reference_origin=entry['reference_origin'], reference_status='linked')
    return result
