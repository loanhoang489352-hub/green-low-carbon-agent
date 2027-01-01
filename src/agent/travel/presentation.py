"""Bounded display snapshots for authenticated manual conversation history.

The caller supplies the final response already shown to this conversation's
owner. This pure projection does no reads, routing or provider calls, and stores
only whitelisted household display cards, no raw profile, context pack, traces,
identities or raw provider payloads.
Day geometry and evidence records are copied whole. While choosing, the
separate arrival disclosure is directions only. Never truncate a polyline.
"""
from __future__ import annotations

from collections.abc import Mapping
import json
import math
import urllib.parse


PRESENTATION_MAX_BYTES = 512 * 1024
_MAX_NODES = 100000
_MAX_DEPTH = 18

# Travel render data only. No arbitrary metadata dictionary is admitted.
_FIELDS = frozenset('''
request_kind navigation_requested generation routes recommended weights weather proposal_format unplanned_days
origin destination origin_city destination_city origin_coord destination_coord
itinerary report_allowed schema_version days day city places legs coverage missing_fields
id name lng lat coordinate_system status source provenance provider source_url
poi_id adcode citycode address district queried_at observed_at acquired_at verified_at
origin_id destination_id place_id day_index sequence order from to type mode
line steps instruction description duration duration_min distance distance_km
route_distance_raw_km walking_distance_m walking_distance_km cost_yuan cost_note
fare_source fare_status route_source polyline navigation_url includes_railway
score score_breakdown weather_note data_quality route_geometry distance_duration
fare cost carbon carbon_routes_available carbon_routes_total temp_c temp condition geometry_segments
cycling_ok note code message error failure_type reason alternatives candidates
verified_places total_places verified_legs total_legs route_legs expected_legs
places_total places_requested places_verified legs_total legs_requested legs_verified
route_count resolved_count reused_days http_calls budget_limited budget_reason
requested_count planned_count complete partial unavailable not_loaded remaining
has_map missing_origin missing_hotel omitted_days omitted_legs max_places max_legs
carbon_kg carbon_kg_range low high carbon_status carbon_unit carbon_boundary
carbon_factor carbon_factor_unit carbon_factor_source carbon_factor_version
carbon_reference_scope carbon_formula carbon_assumptions carbon_note
carbon_activity_distance_km boundary unit value factor_unit factor_source formula
carbon_calculation method terms factor divisor emission_kg result_kg rounding_digits
covered_distance_km distance_residual_km factor_version
corroborating_source_url corroborating_source_title corroborating_source_locator corroborating_note
assumptions reference_scope geography reporting_year year version
historical_reference geography_transfer requested_geography evidence_status
source_ref title source_version comparison comparison_status compatible_boundary
scope total_kg day_total_kg carbon_total_kg total_distance_km total_duration_min
total_cost_yuan covered_legs required_legs covered_places required_places
user_constraint assistant_proposal selected proposal available returned_at
budget budget_exhausted max_calls calls deadline_seconds timed_out cancelled
presentation_status omitted_content code_status
unresolved_places weather_status recommendation_basis error_code
selection_status selection_note candidate_alternatives unloaded_place_count unloaded_leg_count
task_id task_version place_index requested_name requested_places observations candidate_count
energy variants easy money carbon priority default_variant basis estimate_note actions fit_reason estimate_label missing_information distinction_note rationale plan_stage plan_status plan_id
utility_rows cny co2 comfort_norm effort_norm soft_penalized comfort_preserved_count comfort effort time title
travel_stage travel_substage confirmed_route
route_scope preview_indexes mobility combination_count candidate_scope missing_services journey_legs role boarding_stop arrival_stop
verification_status recommendation_eligible recommendation_note composition replaced_ends bike_availability connection_status fare_status
known_distance_km known_duration_min known_carbon_kg total_status
arrival_plan access destination_status destination_precision trip_scope trip_date duration_days schedule hotels
choice_stage style_name style_reason nightly_limit strategies transfers selected_hotel straight_line_km search_scope anchor_name hotel_choice_required
personalized_actions action basis
trip_footprints lodging per_person_kg people nights rooms include_return assumed
reading results search_url searched_at cache_status url
'''.split())
_CREDENTIAL_PARAMS = frozenset(('key', 'api_key', 'apikey', 'token', 'access_token',
                               'secret', 'secret_key', 'jscode', 'authorization',
                               'session', 'session_id', 'signature'))
_URL_FIELDS = frozenset(('source_url', 'source_ref', 'carbon_factor_source', 'navigation_url', 'corroborating_source_url', 'url', 'search_url'))
_CURRENT_ORIGINS = frozenset(('当前位置', '我的当前位置', '我现在的位置', '这里', '我这里',
                              '当前地点', '我所在的位置', '这儿', '出发地', '出发',
                              'current location', 'current_location', 'here'))


class _ProjectionLimit(ValueError):
    pass


def _public_url(value):
    """Do not persist credentials if an otherwise displayed URL contains them."""
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        return None
    query = [(key, item) for key, item in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
             if key.lower() not in _CREDENTIAL_PARAMS]
    # Discard URL userinfo; links keep only the public host and optional port.
    netloc = parsed.netloc.rsplit('@', 1)[-1]
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path,
                                   urllib.parse.urlencode(query), parsed.fragment))


def _project(value, budget, depth=0, field=None):
    budget[0] += 1
    if depth > _MAX_DEPTH or budget[0] > _MAX_NODES:
        raise _ProjectionLimit('structure_limit')
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        if len(value) > PRESENTATION_MAX_BYTES:
            raise _ProjectionLimit('size_limit')
        if field == 'source_ref' and not value.startswith(('http://', 'https://')):
            return value  # Registry/source identifiers are not necessarily URLs.
        return _public_url(value) if field in _URL_FIELDS else value
    if isinstance(value, Mapping):
        return {key: _project(item, budget, depth + 1, key)
                for key, item in value.items() if key in _FIELDS}
    if isinstance(value, (list, tuple)):
        return [_project(item, budget, depth + 1, field) for item in value]
    return None


def _get(response, key, default=None):
    return response.get(key, default) if isinstance(response, Mapping) else getattr(response, key, default)


def _omitted(kind, reason):
    return {'schema_version': 1, 'presentation_status': 'omitted_size_limit',
            'tool_result': {'request_kind': kind, 'routes': [],
                            'code': 'HISTORY_PRESENTATION_TOO_LARGE',
                            'missing_fields': ['historical_map_snapshot']}}


def _dedup_redundant_polylines(node):
    """Losslessly omit concatenated polyline when identical geometry_segments exist."""
    if isinstance(node, dict):
        segs = node.get('geometry_segments')
        poly = node.get('polyline')
        if (isinstance(poly, str) and poly and isinstance(segs, list) and segs
                and all(isinstance(s, str) and s for s in segs)
                and poly == ';'.join(segs)):
            node.pop('polyline', None)
        for item in node.values():
            _dedup_redundant_polylines(item)
    elif isinstance(node, list):
        for item in node:
            _dedup_redundant_polylines(item)


def _restore_polylines(node):
    if isinstance(node, dict):
        segs = node.get('geometry_segments')
        if ('polyline' not in node and isinstance(segs, list) and segs
                and all(isinstance(s, str) and s for s in segs)):
            node['polyline'] = ';'.join(segs)
        for item in node.values():
            _restore_polylines(item)
    elif isinstance(node, list):
        for item in node:
            _restore_polylines(item)


def rehydrate_presentation(snapshot: dict | None) -> dict | None:
    """Restore deduplicated polylines losslessly from geometry_segments on read."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get('tool_result'), dict):
        return snapshot
    from copy import deepcopy
    restored = deepcopy(snapshot)
    _restore_polylines(restored['tool_result'])
    return restored


def _arrival_directions(plan):
    """The choice screen renders only this disclosure, never a first-leg map."""
    def route_fields(route):
        out = {k: route[k] for k in ('type', 'line', 'description', 'duration_min',
                                      'composition', 'recommendation_eligible') if k in route}
        steps = route.get('steps')
        if isinstance(steps, list):
            out['steps'] = [step if isinstance(step, str) else {'instruction': step['instruction']}
                            for step in steps if isinstance(step, str)
                            or isinstance(step, Mapping) and isinstance(step.get('instruction'), str)]
        return out

    out = {k: plan[k] for k in ('origin', 'destination', 'status') if k in plan}
    if isinstance(plan.get('access'), Mapping):
        out['access'] = {k: plan['access'][k] for k in ('line', 'description') if k in plan['access']}
    if isinstance(plan.get('routes'), list):
        out['routes'] = [route_fields(route) for route in plan['routes'] if isinstance(route, Mapping)]
    return out


def presentation_snapshot(response) -> dict | None:
    """Return a JSON-safe travel display snapshot, or None for other branches.

    Ownership is enforced by the existing caller/history APIs. This projection
    accepts only the already displayed final travel result; it cannot authorize
    unrelated objects merely because they contain a latitude or a route key.
    """
    result = _get(response, 'tool_result')
    if not isinstance(result, Mapping):
        return None
    kind = result.get('request_kind')
    intent = _get(response, 'intent')
    if kind == 'energy' and intent == 'energy_planning':
        try:
            projected = _project(result, [0])
            plan = result.get('energy')
            if isinstance(plan, Mapping) and isinstance(projected.get('energy'), dict):
                # Preserve preview restrictions across reload. Never infer authorization here.
                if 'can_confirm' in plan:
                    projected['energy']['can_confirm'] = plan['can_confirm'] is True
                if plan.get('confirmation_status') in ('empty', 'unavailable', 'review_required', 'verified'):
                    projected['energy']['confirmation_status'] = plan['confirmation_status']
            snapshot = {'schema_version': 1, 'tool_result': projected}
            if len(json.dumps(snapshot,ensure_ascii=False).encode('utf-8')) > PRESENTATION_MAX_BYTES:
                return _omitted(kind,'size_limit')
            return snapshot
        except _ProjectionLimit:
            return _omitted(kind,'structure_limit')
    if kind not in ('route', 'itinerary'):
        # Legacy travel responses predate request_kind. Other tools, especially
        # household energy plans, never get their payload copied into history.
        if intent != 'travel_planning' or not isinstance(result.get('routes'), list):
            return None
        kind = 'route'
    elif intent not in (None, 'travel_planning'):
        return None
    origin = result.get('origin')
    if ((isinstance(origin, str) and origin.strip().lower() in _CURRENT_ORIGINS)
            or result.get('origin_kind') == 'current'
            or result.get('origin_source') in ('browser', 'gps')
            or result.get('location_source') in ('browser', 'gps')):
        # The existing location feature promises not to persist precise browser
        # coordinates. The route line and navigation URL also disclose that fix.
        return {'schema_version': 1, 'presentation_status': 'omitted_private_location',
                'tool_result': {'request_kind': kind, 'routes': [],
                                'code': 'HISTORY_LOCATION_NOT_STORED',
                                'missing_fields': ['historical_map_snapshot']}}
    try:
        choice = result.get('itinerary') if kind == 'itinerary' else None
        directions_only = bool(isinstance(choice, Mapping) and choice.get('choice_stage') in ('stop', 'hotel', 'missing')
                               and isinstance(choice.get('arrival_plan'), Mapping))
        if directions_only:
            result = {**result, 'itinerary': {**choice, 'arrival_plan': _arrival_directions(choice['arrival_plan'])}}
        projected = _project(result, [0])
        projected['request_kind'] = kind
        if kind == 'route' and isinstance(projected.get('routes'), list):
            for raw, card in zip(result['routes'], projected['routes']):
                key = raw.get('choice_id') if isinstance(raw, Mapping) else None
                if isinstance(key, str) and len(key) == 32 and all(c in '0123456789abcdef' for c in key):
                    card['choice_id'] = key
                    if isinstance(projected.get('recommended'), dict) and key == result['recommended'].get('choice_id'):
                        projected['recommended']['choice_id'] = key
                    if key == result.get('confirmed_choice_id'):
                        projected['confirmed_choice_id'] = key
        if kind == 'itinerary' and isinstance(projected.get('itinerary'), dict):
            if directions_only:
                projected['itinerary']['history_scope'] = 'arrival_directions'
            elif choice.get('history_scope') == 'public_days':
                projected['itinerary']['history_scope'] = 'public_days'
            progress = result['itinerary'].get('choice_progress')
            fields = ('confirmed', 'remaining', 'total')
            if (isinstance(progress, Mapping)
                    and all(type(progress.get(k)) is int and progress[k] >= 0 for k in fields)
                    and 0 < progress['total'] == progress['confirmed'] + progress['remaining']):
                projected['itinerary']['choice_progress'] = {k: progress[k] for k in fields}
        snapshot = {'schema_version': 1, 'tool_result': projected}
        suggestions = _get(response, 'suggestions') or []
        if isinstance(suggestions, (list, tuple)):
            # Suggestions are already UI-visible strings, never arbitrary maps.
            snapshot['suggestions'] = [value for value in suggestions if isinstance(value, str)]
        encoded = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        if len(encoded.encode('utf-8')) > PRESENTATION_MAX_BYTES:
            _dedup_redundant_polylines(projected)
            encoded = json.dumps(snapshot, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        if len(encoded.encode('utf-8')) > PRESENTATION_MAX_BYTES:
            return _omitted(kind, 'size_limit')
        return snapshot
    except _ProjectionLimit as exc:
        return _omitted(kind, str(exc))
