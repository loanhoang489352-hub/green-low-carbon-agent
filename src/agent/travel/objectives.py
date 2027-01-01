"""Finite read-only comparison capabilities. Only labels cross the model boundary."""
from __future__ import annotations

import os

LABELS = {
    'carbon': '低碳优先', 'changes': '少换乘', 'duration': '时间优先',
    'walk': '少步行', 'fare': '跨城票价优先', 'alternative': '备选走法',
}
MODEL_CHOICES = frozenset(LABELS) - {'alternative'}


def accepted(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= 3
            or any(type(v) is not str or v not in MODEL_CHOICES for v in value)
            or len(set(value)) != len(value)):
        return []
    return value.copy()


def model_enabled():
    return (os.getenv('GREEN_AGENT_LOOP_DECIDER', 'model').strip().lower() != 'rules'
            and os.getenv('GREEN_AGENT_CENTRAL_LOOP', '1').strip().lower() not in ('0','false','off'))


def single_goal(value, goals):
    return value if value in ('fare', 'walk') and value not in goals else None


def followups(model, checked, *, intercity):
    # Only evaluate this branch after observing a single distinct combination.
    proposal = model.get('proposal') or {}
    first = single_goal(proposal.get('if_single'), checked) if model_enabled() else None
    if first and (first != 'fare' or intercity):
        yield first, 'model_if_single'
    for goal in ('fare', 'walk', 'alternative'):
        if goal != first and goal not in checked and (goal != 'fare' or intercity):
            yield goal, 'fallback'


def policy(model):
    proposed = accepted((model.get('proposal') or {}).get('compare_by')) if model_enabled() else []
    pinned = ['changes'] if model.get('trip_style') == 'compact' else []
    defaults = ['carbon','duration','changes']
    # Required checks cannot be removed by the model. Optional checks are
    # evaluated only when proposed or when the first results collapse.
    seen = set()
    for origin, fields in [('preference',pinned), ('model',proposed), ('rules',defaults)]:
        for field in fields:
            if field not in seen:
                seen.add(field)
                yield field, origin


def walking_km(route):
    if route['type'] == '步行':
        return route['distance_km']
    if route['type'] in ('骑行', '自驾'):
        return 0
    parts = route.get('journey_legs') or []
    walk = [p.get('distance_km') for p in parts if p.get('mode') == 'walking']
    from .strategies import number
    return sum(walk) if walk and all(number(km) for km in walk) else None

