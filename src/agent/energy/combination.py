"""Describe household action scopes without inventing joint savings.

Template identities only identify possible shared scopes. They do not allocate a
household baseline or establish independent end uses or measured effects.
"""
from __future__ import annotations

from collections import Counter
import math

from .variants import quantified_fields


_KNOWN_IDS = frozenset({
    'ac_temp_up_1c', 'ac_clean_filter', 'led_replace_incandescent',
    'unplug_standby', 'fridge_temp_setting', 'water_heater_off_peak',
    'water_heater_temp_down', 'washer_full_load', 'water_repair_drip',
    'water_low_flow_shower', 'water_bathing_shorter', 'gas_stove_pot_match',
    'gas_water_heater_insulation', 'dishwasher_off_peak', 'electric_heater_temp',
    'range_hood_short_use', 'rice_cooker_insulation', 'toilet_dual_flush',
    'gas_stove_flame_adjust',
})
_SCOPES = (
    ('space_cooling', frozenset({'ac_temp_up_1c', 'ac_clean_filter'}),
     'shared_appliance_scope'),
    ('electric_hot_water', frozenset({'water_heater_off_peak', 'water_heater_temp_down'}),
     'shared_hot_water_scope'),
    ('shower_water', frozenset({'water_low_flow_shower', 'water_bathing_shorter'}),
     'shared_shower_flow_duration'),
    ('gas_cooking', frozenset({'gas_stove_pot_match', 'gas_stove_flame_adjust'}),
     'shared_appliance_scope'),
)
_METRICS = ('estimated_saving_cny', 'estimated_saving_co2_kg',
            'estimated_saving_kwh', 'estimated_saving_water_m3')
_ELECTRICITY_IDS = frozenset({
    'ac_temp_up_1c', 'ac_clean_filter', 'led_replace_incandescent',
    'unplug_standby', 'fridge_temp_setting', 'water_heater_off_peak',
    'water_heater_temp_down', 'washer_full_load', 'dishwasher_off_peak',
    'electric_heater_temp', 'range_hood_short_use', 'rice_cooker_insulation',
})
_NOTE = ('单项年度参考值不等于组合收益；共同基线尚未分摊，联合效果模型尚未校准，'
         '多个行动暂不合计。共享范围仅依据已有模板，不代表实测端用途或确定的重叠量。'
         '购置及维修成本未计入，不代表实测、经核证或净收益。')


def assess_combination(actions):
    """Return derived values and original positions, without changing actions."""
    if not isinstance(actions, list) or any(not isinstance(action, dict) for action in actions):
        raise ValueError('household actions must be a list of dictionaries')

    ids = [action.get('id') for action in actions]
    recognized = [isinstance(action_id, str) and action_id in _KNOWN_IDS for action_id in ids]
    counts = Counter(action_id for action_id in ids if isinstance(action_id, str))
    unknown_positions = [position for position, known in enumerate(recognized, 1) if not known]
    duplicate_positions = [position for position, action_id in enumerate(ids, 1)
                           if isinstance(action_id, str) and counts[action_id] > 1]
    fields = [quantified_fields(action) for action in actions]

    shared_scopes = []
    for scope_id, members, reason in _SCOPES:
        positions = []
        for position, (action_id, action_fields) in enumerate(zip(ids, fields), 1):
            in_scope = isinstance(action_id, str) and action_id in members
            if scope_id == 'electric_hot_water' and action_id == 'water_bathing_shorter':
                in_scope = 'estimated_saving_kwh' in action_fields
            if in_scope:
                positions.append(position)
        if len(positions) > 1:
            shared_scopes.append({'scope_id': scope_id, 'positions': positions, 'reason': reason})
    if 'unplug_standby' in ids:
        positions = [position for position, (action_id, action_fields) in enumerate(zip(ids, fields), 1)
                     if isinstance(action_id, str) and action_id in _ELECTRICITY_IDS
                     or action_id == 'water_bathing_shorter' and 'estimated_saving_kwh' in action_fields]
        if len(positions) > 1:
            shared_scopes.append({'scope_id': 'standby_unallocated', 'positions': positions,
                                  'reason': 'standby_baseline_not_allocated'})

    metrics = {}
    for metric in _METRICS:
        values = [float(action[metric]) for action, action_fields in zip(actions, fields)
                  if metric in action_fields]
        reference_sum = sum(values) if values else None
        if reference_sum is not None:
            reference_sum = round(reference_sum, 3) if math.isfinite(reference_sum) else None
        status = ('unquantified' if not values else
                  'single_action_reference' if len(actions) == 1 else 'joint_baseline_unallocated')
        metrics[metric] = {
            'status': status, 'reference_sum': reference_sum,
            'combined_value': values[0] if len(actions) == 1 and values else None,
            'quantified_count': len(values), 'unknown_count': len(actions) - len(values),
        }

    return {
        'schema_version': 1, 'basis': 'existing_template_scopes_not_measured_end_uses',
        'baseline_status': 'not_allocated', 'joint_model_status': 'not_calibrated',
        'action_count': len(actions), 'shared_scopes': shared_scopes,
        'unknown_positions': unknown_positions, 'duplicate_positions': duplicate_positions,
        'metrics': metrics, 'verified_savings': None, 'note': _NOTE,
    }
