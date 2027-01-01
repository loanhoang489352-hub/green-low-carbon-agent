"""Pure records of the existing household candidate filters, not new ranking."""
from copy import deepcopy
from datetime import datetime
import re

from .policies import APPLIANCE_SAVINGS


SCOPE = 'household_candidate_constraints_only'
RULE_SET = 'existing_household_rules_v1'
RULE_SET_V2 = 'scoped_utility_rules_v2'
_VALID_RULE_SETS = {RULE_SET, RULE_SET_V2}
_PRIORITIES = {'easy', 'money', 'comfort', 'environment', 'eco', 'balanced', 'other', 'unknown'}
_COMFORT = {'ac_temp_up_1c', 'water_heater_temp_down', 'electric_heater_temp', 'water_bathing_shorter'}
_GUARDS = {'GUARD_NO_APPLIANCES', 'GUARD_UNKNOWN_CITY', 'GUARD_ZERO_USAGE', 'GUARD_EXTREME_VALUES',
           'GUARD_MISSING_INFO'}
_INPUT_KEYS = {'priority', 'already_doing', 'excluded_actions', 'uses_gas', 'has_drip',
               'has_incandescent', 'ac_temp_at_least_26', 'explicit_electric_water_heater'}
_PROVENANCE_KEYS = {'priority_value', 'priority_source', 'priority_status', 'profile_priority_value',
    'profile_priority_source', 'profile_priority_status', 'profile_priority_overridden',
    'profile_updated_at', 'wiki', 'inferred'}
_FIELDS = {'schema_version', 'scope', 'rule_set', 'stage', 'plan_id', 'run_id', 'task_id',
           'task_version', 'provenance', 'candidate_ids', 'kept_ids', 'inputs', 'decisions', 'guard_code'}
_DECISION_FIELDS = {'action_id', 'outcome', 'reason', 'matched_already_doing', 'matched_excluded_actions'}


def _get(value, name, default=None):
    return value.get(name, default) if isinstance(value, dict) else getattr(value, name, default)


def _priority(value):
    if value is None or value == '':
        return 'unknown'
    return value if isinstance(value, str) and value in _PRIORITIES else 'other'


def _known_ids(values):
    return list(dict.fromkeys(value for value in values or []
                              if isinstance(value, str) and value in APPLIANCE_SAVINGS))


def _decide(candidate_ids, inputs, *, comfort_hard_exclude: bool = True):
    decisions, applicable = [], []
    for action in candidate_ids:
        done = action in inputs['already_doing']
        excluded = action in inputs['excluded_actions']
        reason = None
        if done or excluded:
            reason = 'already_doing_or_excluded'
        elif action.startswith('gas_') and inputs['uses_gas'] is not True:
            reason = 'gas_not_explicitly_used'
        elif action == 'water_repair_drip' and inputs['has_drip'] is not True:
            reason = 'drip_not_explicitly_present'
        elif action == 'led_replace_incandescent' and inputs['has_incandescent'] is not True:
            reason = 'incandescent_not_explicitly_present'
        elif action == 'ac_temp_up_1c' and inputs['ac_temp_at_least_26'] is True:
            reason = 'existing_ac_temperature_at_least_26'
        elif action.startswith('water_heater_') and not inputs['explicit_electric_water_heater']:
            reason = 'electric_water_heater_not_explicit'
        row = {'action_id': action, 'outcome': 'excluded' if reason else 'kept',
               'reason': reason or 'eligible_existing_rules',
               'matched_already_doing': done, 'matched_excluded_actions': excluded}
        decisions.append(row)
        if reason is None:
            applicable.append(row)
    # Preserve the original cap-before-comfort order: no backfill after comfort.
    for row in applicable[12:]:
        row.update(outcome='not_considered', reason='candidate_limit_before_comfort')
    if comfort_hard_exclude and inputs['priority'] == 'comfort':
        for row in applicable[:12]:
            if row['action_id'] in _COMFORT:
                row.update(outcome='excluded', reason='comfort_priority')
    return [row['action_id'] for row in decisions if row['outcome'] == 'kept'], decisions


def evaluate_candidates(ids, profile, *, comfort_hard_exclude: bool = True):
    """Apply household filters, with explicit separation of hard constraints vs soft comfort ranking.

    When comfort_hard_exclude=False (D2 utility_v2 mode), 'comfort' priority does NOT hard-delete
    actions; only explicit excluded_actions / already_doing / objective equipment constraints exclude.
    """
    candidates = _known_ids(ids)
    already_doing = _known_ids(_get(profile, 'already_doing'))
    excluded_actions = _known_ids(_get(profile, 'excluded_actions'))
    temperature_reached = ('ac_temp_up_1c' in candidates and 'ac_temp_up_1c' not in already_doing
                           and 'ac_temp_up_1c' not in excluded_actions)
    temperature = _get(profile, 'ac_temp_setting') if temperature_reached else None
    inputs = {'priority': _priority(_get(profile, 'priority')),
        'already_doing': already_doing,
        'excluded_actions': excluded_actions,
        **{name: _get(profile, name) if type(_get(profile, name)) is bool else None
           for name in ('uses_gas', 'has_drip', 'has_incandescent')},
        'ac_temp_at_least_26': None if temperature is None else float(temperature) >= 26,
        'explicit_electric_water_heater': any(appliance in ('电热水器', 'electric_water_heater')
                                            for appliance in _get(profile, 'appliances', []))}
    kept, decisions = _decide(candidates, inputs, comfort_hard_exclude=comfort_hard_exclude)
    rule_set = RULE_SET if comfort_hard_exclude else RULE_SET_V2
    application = {'schema_version': 1, 'scope': SCOPE, 'rule_set': rule_set,
        'stage': 'rules_evaluated', 'plan_id': None, 'run_id': None, 'task_id': None,
        'task_version': None, 'provenance': None, 'candidate_ids': candidates,
        'kept_ids': kept, 'inputs': inputs, 'decisions': decisions, 'guard_code': None}
    return list(kept), normalize_application(application)


def _ids(value):
    if (not isinstance(value, list) or len(value) > len(APPLIANCE_SAVINGS)
            or any(not isinstance(item, str) or item not in APPLIANCE_SAVINGS for item in value)
            or len(set(value)) != len(value)):
        raise ValueError('invalid household application candidate identities')
    return value


def _time(value):
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 64 or not ('T' in value or ' ' in value):
        raise ValueError('invalid household application source time')
    datetime.fromisoformat(value)
    return value


def _provenance(value):
    if value is None:
        return None
    if (not isinstance(value, dict) or set(value) != _PROVENANCE_KEYS
            or value['priority_value'] not in _PRIORITIES or value['profile_priority_value'] not in _PRIORITIES
            or value['priority_source'] not in {'current_turn', 'task_constraint', 'temporary_overlay', 'resolved_profile'}
            or value['profile_priority_source'] not in {'chat_explicit', 'user_form', 'legacy_profile', 'unknown'}
            or value['priority_status'] not in {'provided', 'confirmed', 'estimated', 'unconfirmed', 'unknown'}
            or value['profile_priority_status'] not in {'confirmed', 'estimated', 'unconfirmed', 'unknown'}
            or type(value['profile_priority_overridden']) is not bool
            or value['wiki'] != 'not_used_by_rules' or value['inferred'] != 'not_used_by_rules'):
        raise ValueError('invalid household application source context')
    _time(value['profile_updated_at'])
    expected_override = (value['profile_priority_value'] != 'unknown'
                         and value['profile_priority_value'] != value['priority_value'])
    if value['profile_priority_overridden'] is not expected_override:
        raise ValueError('inconsistent household priority override')
    if (value['profile_priority_status'] in {'confirmed', 'estimated'}
            and value['profile_priority_source'] not in {'chat_explicit', 'user_form'}):
        raise ValueError('unsupported household priority confirmation')
    if ((value['priority_source'] != 'resolved_profile') != (value['priority_status'] == 'provided')):
        raise ValueError('inconsistent household overlay source')
    if (value['priority_status'] in {'confirmed', 'estimated'} and
            (value['priority_value'] != value['profile_priority_value']
             or value['priority_status'] != value['profile_priority_status'])):
        raise ValueError('inconsistent household resolved priority')
    return value


def normalize_application(value):
    """Validate a bounded application record without laundering unknown fields."""
    if (not isinstance(value, dict) or set(value) != _FIELDS
            or type(value['schema_version']) is not int or value['schema_version'] != 1
            or value['scope'] != SCOPE or value['rule_set'] not in _VALID_RULE_SETS
            or value['stage'] not in {'rules_evaluated', 'not_evaluated'}):
        raise ValueError('invalid household application schema')
    for key in ('plan_id', 'run_id', 'task_id'):
        item = value[key]
        pattern = r'[A-Za-z0-9_.:-]{1,128}' if key == 'plan_id' else r'[A-Za-z0-9_-]{1,80}'
        if item is not None and (not isinstance(item, str) or re.fullmatch(pattern, item) is None):
            raise ValueError('invalid household application binding')
    version = value['task_version']
    if (version is not None and (type(version) is not int or version < 1)
            or (value['task_id'] is None) != (version is None)):
        raise ValueError('invalid household application task version')
    _provenance(value['provenance'])
    candidates, kept = _ids(value['candidate_ids']), _ids(value['kept_ids'])
    if value['stage'] == 'not_evaluated':
        if (value['guard_code'] not in _GUARDS or candidates or kept or value['decisions'] != []
                or value['inputs'] is not None):
            raise ValueError('blocked household rules were not evaluated')
    else:
        inputs = value['inputs']
        if (value['guard_code'] is not None or not isinstance(inputs, dict) or set(inputs) != _INPUT_KEYS
                or inputs['priority'] not in _PRIORITIES
                or any(inputs[key] is not None and type(inputs[key]) is not bool
                       for key in ('uses_gas', 'has_drip', 'has_incandescent', 'ac_temp_at_least_26'))
                or type(inputs['explicit_electric_water_heater']) is not bool):
            raise ValueError('invalid household application inputs')
        _ids(inputs['already_doing']); _ids(inputs['excluded_actions'])
        if value['provenance'] is not None and value['provenance']['priority_value'] != inputs['priority']:
            raise ValueError('household source priority differs from applied rules')
        decisions = value['decisions']
        if (not isinstance(decisions, list) or len(decisions) != len(candidates)
                or any(not isinstance(row, dict) or set(row) != _DECISION_FIELDS
                    or type(row['matched_already_doing']) is not bool
                    or type(row['matched_excluded_actions']) is not bool for row in decisions)):
            raise ValueError('invalid household application outcomes')
        expected_kept, expected = _decide(
            candidates, inputs, comfort_hard_exclude=(value['rule_set'] == RULE_SET)
        )
        if kept != expected_kept or decisions != expected:
            raise ValueError('household application rules mismatch')
    return deepcopy(value)


def optional_application(value):
    try:
        return normalize_application(value)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def blocked_application(plan_id, warning):
    code = warning.split(':', 1)[0] if isinstance(warning, str) else None
    return normalize_application({'schema_version': 1, 'scope': SCOPE, 'rule_set': RULE_SET,
        'stage': 'not_evaluated', 'plan_id': plan_id, 'run_id': None, 'task_id': None,
        'task_version': None, 'provenance': None, 'candidate_ids': [], 'kept_ids': [],
        'inputs': None, 'decisions': [], 'guard_code': code})


def bind_application(application, *, plan_id, run_id=None, task_id=None, task_version=None, provenance=None):
    result = normalize_application(application)
    result.update(plan_id=plan_id, run_id=run_id, task_id=task_id,
                  task_version=task_version, provenance=deepcopy(provenance))
    return normalize_application(result)


def source_context(profile, main_profile, *, task_hints=None, current_hints=None, temporary_overlay=None):
    """Describe the values actually merged at prepare, without promoting notes."""
    main_profile = main_profile if isinstance(main_profile, dict) else {}
    behavior = main_profile.get('behavior_profile')
    usage = behavior.get('home_energy_usage') if isinstance(behavior, dict) else None
    usage = usage if isinstance(usage, dict) else {}
    raw = usage.get('priority')
    evidence = usage.get('_evidence')
    evidence = evidence.get('priority') if isinstance(evidence, dict) else None
    evidence = evidence if isinstance(evidence, dict) else {}
    matches = ('value' in evidence and type(evidence['value']) is type(raw) and evidence['value'] == raw)
    source = evidence.get('source') if matches else None
    source = source if isinstance(source, str) else None
    status = evidence.get('status') if matches else None
    status = status if isinstance(status, str) else None
    if raw is None or raw == '':
        profile_source, profile_status = 'unknown', 'unknown'
    elif isinstance(raw, str) and source in {'chat_explicit', 'user_form'}:
        profile_source = source
        profile_status = status if status in {'confirmed', 'estimated'} else (
            'unknown' if status in {'unknown', 'skipped'} else 'unconfirmed')
    else:
        profile_source, profile_status = 'legacy_profile', 'unconfirmed'
    actual = _get(profile, 'priority')
    selected_source, selected_status = 'resolved_profile', 'unconfirmed'
    for hints, label in ((current_hints, 'current_turn'), (task_hints, 'task_constraint'),
                         (temporary_overlay, 'temporary_overlay')):
        if (isinstance(hints, dict) and isinstance(hints.get('priority'), str)
                and type(hints['priority']) is type(actual) and hints['priority'] == actual):
            selected_source, selected_status = label, 'provided'
            break
    else:
        if type(actual) is type(raw) and actual == raw:
            selected_status = profile_status
        elif actual is None or actual == '':
            selected_status = 'unknown'
    try:
        updated_at = _time(main_profile.get('updated_at'))
    except (ValueError, TypeError, OverflowError):
        updated_at = None
    result = {'priority_value': _priority(actual), 'priority_source': selected_source,
        'priority_status': selected_status, 'profile_priority_value': _priority(raw),
        'profile_priority_source': profile_source, 'profile_priority_status': profile_status,
        'profile_priority_overridden': _priority(raw) != 'unknown' and _priority(raw) != _priority(actual),
        'profile_updated_at': updated_at, 'wiki': 'not_used_by_rules', 'inferred': 'not_used_by_rules'}
    return deepcopy(_provenance(result))


def exclusion_summary(application):
    record = optional_application(application)
    if record is None or record['stage'] != 'rules_evaluated':
        return ''
    labels = {'already_doing_or_excluded': '已在做或已明确排除',
        'gas_not_explicitly_used': '未明确使用燃气', 'drip_not_explicitly_present': '未明确存在滴漏',
        'incandescent_not_explicitly_present': '未明确存在白炽灯',
        'existing_ac_temperature_at_least_26': '原空调设定已达到既有26℃条件',
        'electric_water_heater_not_explicit': '未明确登记电热水器',
        'candidate_limit_before_comfort': '原候选数量上限',
        'comfort_priority': '本轮保持舒适优先'}
    groups = {}
    for row in record['decisions']:
        if row['outcome'] != 'kept':
            groups.setdefault(row['reason'], []).append(APPLIANCE_SAVINGS[row['action_id']].title)
    if not groups:
        return ''
    clauses = [labels[reason] + '：' + ('未继续评估' if reason == 'candidate_limit_before_comfort' else '未纳入')
               + '、'.join(titles) for reason, titles in groups.items()]
    return '候选筛选说明：' + '；'.join(clauses) + '。仅说明候选约束筛选，不代表最终排序或实测收益。'
