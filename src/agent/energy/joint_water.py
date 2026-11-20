"""Explicit-input shower joint estimate; an unconnected, non-measured sidecar."""
from __future__ import annotations

from datetime import date
import math
import re

_UNITS = {'flow': 'L/min', 'duration': 'min', 'count': 'household_events'}
_KINDS = {'self_reported', 'user_confirmed', 'measured_input', 'scenario'}
_ID = re.compile(r'[A-Za-z0-9_.:-]{1,128}')


class _Invalid(Exception):
    def __init__(self, code, unknown=False):
        self.code, self.unknown = code, unknown


def _required(obj, key):
    if key not in obj or obj[key] is None:
        raise _Invalid('missing_' + key, True)
    return obj[key]


def _identifier(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise _Invalid('invalid_identifier')
    return value


def _revision(value):
    if type(value) is not int or value < 1:
        raise _Invalid('invalid_revision')
    return value


def _day(value):
    if not isinstance(value, str) or re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) is None:
        raise _Invalid('invalid_date')
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Invalid('invalid_date') from None


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Invalid('invalid_number')
    try:
        value = float(value)
    except (ValueError, OverflowError):
        raise _Invalid('invalid_number') from None
    if not math.isfinite(value) or value < 0:
        raise _Invalid('invalid_number')
    return value


def _count(value):
    if type(value) is not int or value < 0:
        raise _Invalid('invalid_household_count')
    _number(value)
    # Event identity must remain exact even when neighbouring integers round to
    # the same IEEE-754 float. Conversion is only a finite-range check here.
    return value


def _evidence(obj, names):
    evidence = _required(obj, 'input_evidence')
    if not isinstance(evidence, dict):
        raise _Invalid('invalid_evidence')
    result = []
    for name in names:
        item = _required(evidence, name)
        if not isinstance(item, dict):
            raise _Invalid('invalid_evidence')
        state = _required(item, 'state')
        if state == 'revoked':
            raise _Invalid('revoked_input', True)
        if state != 'active':
            raise _Invalid('invalid_evidence_state')
        ref = _identifier(_required(item, 'source_ref'))
        kind = _required(item, 'source_kind')
        if not isinstance(kind, str) or kind not in _KINDS:
            raise _Invalid('invalid_source_kind')
        observed = _required(item, 'observed_on')
        _day(observed)
        result.append({'field': name, 'source_ref': ref, 'source_kind': kind,
                       'observed_on': observed})
    return result


def evaluate_shower_joint_effect(baseline, intervention, bindings):
    """Return estimated m³ for a single, bound household shower activity window.

    Missing inputs never receive defaults. Negative saving means increased use;
    neither active input evidence nor this calculation verifies actual savings.
    """
    result = {'schema_version': 1, 'scope': 'shower_water_joint_estimate_only',
              'status': 'unknown', 'formula_id': 'shower_flow_duration_conservation_v1',
              'metrics': {'water_m3': None, 'kwh': None, 'carbon_kg': None,
                          'cost_cny': None, 'net_cost_cny': None},
              'unknown_reasons': [], 'verified_savings': None}
    try:
        if any(not isinstance(obj, dict) for obj in (baseline, intervention, bindings)):
            raise _Invalid('invalid_object')
        for obj in (baseline, intervention):
            if type(_required(obj, 'schema_version')) is not int or obj['schema_version'] != 1:
                raise _Invalid('unsupported_schema')
            if _required(obj, 'input_units') != _UNITS:
                raise _Invalid('incompatible_units')
            _identifier(_required(obj, 'baseline_id'))
            _identifier(_required(obj, 'instance_id'))
            _revision(_required(obj, 'baseline_revision'))
            start, end = _day(_required(obj, 'period_start')), _day(_required(obj, 'period_end'))
            if start >= end:
                raise _Invalid('invalid_period')
        if _required(baseline, 'end_use') != 'shower_water':
            raise _Invalid('incompatible_end_use')
        if _required(baseline, 'population_scope') != 'household_total':
            raise _Invalid('incompatible_population_scope')
        for key in ('baseline_id', 'baseline_revision', 'instance_id', 'period_start', 'period_end'):
            if baseline[key] != intervention[key]:
                raise _Invalid('incompatible_' + key)
        plan_id = _identifier(_required(bindings, 'plan_id'))
        artifact_version = _revision(_required(bindings, 'artifact_version'))
        intervention_id = _identifier(_required(intervention, 'intervention_id'))
        q0 = _number(_required(baseline, 'flow_lpm_before'))
        t0 = _number(_required(baseline, 'minutes_before'))
        n = _count(_required(baseline, 'household_shower_count'))
        q1 = _number(_required(intervention, 'flow_lpm_after'))
        t1 = _number(_required(intervention, 'minutes_after'))
        if n != _count(_required(intervention, 'household_shower_count')):
            raise _Invalid('frequency_changed_requires_other_model', True)
        refs = _required(intervention, 'effect_refs')
        if not isinstance(refs, list) or not 1 <= len(refs) <= 2:
            raise _Invalid('invalid_effect_refs')
        ids, kinds = set(), set()
        for ref in refs:
            if not isinstance(ref, dict):
                raise _Invalid('invalid_effect_refs')
            identity = _identifier(_required(ref, 'effect_id'))
            kind = _required(ref, 'kind')
            if not isinstance(kind, str) or kind not in ('flow', 'duration'):
                raise _Invalid('invalid_effect_kind')
            if identity in ids or kind in kinds:
                raise _Invalid('duplicate_effect')
            ids.add(identity); kinds.add(kind)
        if (q0 != q1 and 'flow' not in kinds) or (t0 != t1 and 'duration' not in kinds):
            raise _Invalid('unbound_dimension_change')
        evidence = _evidence(baseline, ('flow_lpm_before', 'minutes_before', 'household_shower_count'))
        evidence += _evidence(intervention, ('flow_lpm_after', 'minutes_after', 'household_shower_count'))
        before, after = q0 * t0 * n / 1000, q1 * t1 * n / 1000
        flow_ref = (q0 - q1) * t0 * n / 1000
        duration_ref = q0 * (t0 - t1) * n / 1000
        combined = before - after
        independent = flow_ref + duration_ref
        overlap = (q0 - q1) * (t0 - t1) * n / 1000
        if any(not math.isfinite(v) for v in (before, after, combined, independent, overlap)):
            raise _Invalid('arithmetic_overflow')
        result.update(status='estimated_increase' if combined < 0 else 'estimated_from_explicit_inputs',
                      baseline_id=baseline['baseline_id'], baseline_revision=baseline['baseline_revision'],
                      instance_id=baseline['instance_id'], period_start=baseline['period_start'],
                      period_end=baseline['period_end'], period_end_exclusive=True,
                      intervention_id=intervention_id,
                      bindings={'plan_id': plan_id, 'artifact_version': artifact_version},
                      effect_refs=[{'effect_id': r['effect_id'], 'kind': r['kind']}
                                   for r in sorted(refs, key=lambda r: r['effect_id'])],
                      input_evidence_refs=evidence,
                      assumptions=['Same household shower count in both states; input values do not prove execution.',
                                   'Only this water end use is covered; no plan-wide, cost or carbon total.'])
        result['metrics']['water_m3'] = {'before_value': before, 'after_value': after,
            'combined_saving': combined, 'independent_reference_sum': independent,
            'overlap_amount': overlap, 'unit': 'm3'}
    except _Invalid as error:
        result['status'] = 'unknown' if error.unknown else 'rejected'
        result['unknown_reasons'] = [error.code]
    return result
