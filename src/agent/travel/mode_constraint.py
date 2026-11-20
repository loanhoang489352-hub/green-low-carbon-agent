"""One existing route-mode classification and a bounded result filter.

Inputs have already passed the caller's original geometry checks.  This module
does not rank routes, infer preferences, or turn an unrestricted request into a
new restriction.  Positions refer to that geometry-validated candidate list.
"""
from copy import deepcopy


MODE_TYPES = {
    'transit': frozenset({'公交+地铁', '公交', '地铁', '公共交通（含铁路）'}),
    'cycling': frozenset({'骑行'}),
    'walking': frozenset({'步行'}),
    'driving': frozenset({'自驾'}),
}
_MODES = frozenset({'all', *MODE_TYPES})
_PUBLIC_TYPES = frozenset().union(*MODE_TYPES.values())
_MAX_ROUTES = 8  # Existing public_leg route capacity, not a new search budget.


def normalize_mode(mode):
    if not isinstance(mode, str) or mode not in _MODES:
        raise ValueError('invalid saved travel mode')
    return mode


def _candidates(routes):
    if (not isinstance(routes, list) or len(routes) > _MAX_ROUTES
            or any(not isinstance(route, dict) for route in routes)):
        raise ValueError('invalid bounded travel route candidates')
    return routes


def _matches(route, mode):
    kind = route.get('type')
    return mode == 'all' or isinstance(kind, str) and kind in MODE_TYPES[mode]


def filter_routes(routes, mode):
    """Return unchanged ordered copies and only public positional decisions."""
    mode = normalize_mode(mode)
    routes = _candidates(routes)
    kept, positions, excluded = [], [], []
    for position, route in enumerate(routes, 1):
        if _matches(route, mode):
            kept.append(deepcopy(route))
            positions.append(position)
        else:
            kind = route.get('type')
            excluded.append({'position': position,
                'type': kind if isinstance(kind, str) and kind in _PUBLIC_TYPES else 'unsupported'})
    return kept, {'schema_version': 1, 'scope': 'public_adjacent_leg_mode_filter_only',
        'requested_mode': mode, 'candidate_count': len(routes),
        'kept_positions': positions, 'excluded': excluded}


def routes_match_mode(routes, mode):
    """Check mode consistency only; route validity remains the caller's guard."""
    try:
        mode = normalize_mode(mode)
        return all(_matches(route, mode) for route in _candidates(routes))
    except (ValueError, TypeError):
        return False
