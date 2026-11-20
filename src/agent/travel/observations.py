"""Strict public evidence projection; never a prompt, address or GPS archive."""
from datetime import datetime
import hashlib
import json
import math
import re


MAX_RECORD_BYTES = 256 * 1024
MAX_RUN_BYTES = 1024 * 1024
MAX_RECORDS = 32
PLACE_SOURCE = '高德地点检索 API'
ROUTE_SOURCE = '高德路径规划 API'
_POINT_STATUSES = {'verified', 'normalized_name', 'assistant_proposed_candidate'}
_MISSING = {'unmatched', 'ambiguous', 'city_required', 'provider_not_configured',
            'provider_unavailable', 'provider_timeout', 'provider_capacity', 'provider_rate_limited', 'not_loaded'}
_MODES = {'步行', '骑行', '公交', '地铁', '公交+地铁', '自驾', '公共交通（含铁路）'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _time(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError('invalid public evidence time')
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError('public evidence time must have timezone')
    return value


def _number(value, low=0, high=1e9):
    if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError('invalid public evidence number')
    return value


def public_point(value):
    from .journey import _safe_name, _matches_city
    if not isinstance(value, dict):
        raise ValueError('public point required')
    identity, name, city = value.get('id'), value.get('name'), value.get('city')
    if (not isinstance(identity, str) or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', identity) is None
            or not isinstance(name, str) or not 2 <= len(name) <= 120 or not _safe_name(name)
            or re.search(r'\d{7,}|@|://', name)
            or not isinstance(city, str) or not 2 <= len(city) <= 30
            or value.get('status') != 'verified' or value.get('source') != PLACE_SOURCE
            or value.get('coordinate_system') != 'gcj02'
            or not _matches_city({'adcode': value.get('adcode'), 'cityname': city}, city)):
        raise ValueError('invalid public point provenance')
    status = value.get('selection_status', 'verified')
    if status not in _POINT_STATUSES | {'user_confirmed'}:
        raise ValueError('invalid point selection status')
    return {'id': identity, 'name': name, 'city': city, 'adcode': str(value['adcode']),
            'lng': _number(value.get('lng'), -180, 180), 'lat': _number(value.get('lat'), -90, 90),
            'coordinate_system': 'gcj02', 'status': 'verified', 'source': PLACE_SOURCE,
            'verified_at': _time(value.get('verified_at')), 'selection_status': status}


def _line(value, *, minimum=2):
    if not isinstance(value, str) or len(value.encode('utf-8')) > MAX_RECORD_BYTES:
        raise ValueError('invalid public road geometry')
    points = value.split(';')
    if len(points) < minimum:
        raise ValueError('incomplete public road geometry')
    for pair in points:
        if re.fullmatch(r'-?\d+(?:\.\d+)?,-?\d+(?:\.\d+)?', pair) is None:
            raise ValueError('invalid public road coordinate')
        lng, lat = map(float, pair.split(','))
        _number(lng, -180, 180); _number(lat, -90, 90)
    return value  # Copy exact provider segments; never join across a gap.


def public_leg(leg, origin, destination):
    """Normalize road values without inventing a query timestamp."""
    from .journey import _city
    origin, destination = public_point(origin), public_point(destination)
    if (not isinstance(leg, dict) or leg.get('origin') != origin['id']
            or leg.get('destination') != destination['id'] or _city(origin['city']) != _city(destination['city'])
            or leg.get('status') not in ('verified', 'unavailable')
            or not isinstance(leg.get('routes'), list) or len(leg['routes']) > 8):
        raise ValueError('invalid public adjacent leg')
    routes = []
    if leg['status'] == 'verified':
        if leg.get('source') != ROUTE_SOURCE or not leg['routes']:
            raise ValueError('invalid public route provenance')
        for route in leg['routes']:
            if not isinstance(route, dict) or route.get('type') not in _MODES:
                raise ValueError('invalid public route mode')
            result = {'type': route['type'], 'distance_km': _number(route.get('distance_km')),
                      'duration_min': _number(route.get('duration_min')), 'polyline': _line(route.get('polyline'))}
            if 'geometry_segments' in route:
                segments = route['geometry_segments']
                if not isinstance(segments, list) or len(segments) > 10000:
                    raise ValueError('invalid public route segments')
                result['geometry_segments'] = [_line(segment, minimum=1) for segment in segments]
            routes.append(result)
    elif leg['routes']:
        raise ValueError('unavailable leg cannot claim routes')
    return {'origin': origin, 'destination': destination, 'status': leg['status'],
            'source': ROUTE_SOURCE, 'routes': routes}


def encode_observation(task_id, task_version, event, *, run_id=None):
    if (not isinstance(task_id, str) or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', task_id) is None
            or type(task_version) is not int or task_version < 1 or not isinstance(event, dict)
            or set(event) - {'kind', 'day', 'position', 'signature', 'point', 'status',
                             'candidate_count', 'leg', 'origin', 'destination', 'observed_at'}):
        raise ValueError('invalid public observation binding')
    kind, day, position = event.get('kind'), event.get('day'), event.get('position')
    signature = event.get('signature')
    if (kind not in ('point', 'place_status', 'leg') or type(day) is not int or not 1 <= day <= 90
            or type(position) is not int or not 1 <= position <= (2 if kind == 'leg' else 3)
            or not isinstance(signature, str) or re.fullmatch(r'[a-f0-9]{64}', signature) is None):
        raise ValueError('invalid public observation position')
    if kind == 'point':
        point = public_point(event.get('point'))
        if point['selection_status'] == 'user_confirmed':
            raise ValueError('confirmed point is not a new provider observation')
        payload = {'schema_version': 1, 'acquisition': 'provider_query', 'point': point}
    elif kind == 'place_status':
        status, count = event.get('status'), event.get('candidate_count')
        if status not in _MISSING or type(count) is not int or not 0 <= count <= 6:
            raise ValueError('invalid public observation status')
        payload = {'schema_version': 1, 'acquisition': 'lookup_status',
                   'status': status, 'candidate_count': count}
    else:
        payload = {'schema_version': 1, 'acquisition': 'provider_query',
                   **public_leg(event.get('leg'), event.get('origin'), event.get('destination')),
                   'observed_at': _time(event.get('observed_at'))}
    encoded = canonical(payload)
    if len(encoded.encode('utf-8')) > MAX_RECORD_BYTES:
        raise ValueError('public observation size limit')
    record = {'task_id': task_id, 'task_version': task_version, 'kind': kind, 'day': day,
              'position': position, 'input_signature': signature, 'payload_json': encoded}
    record['payload_sha256'] = hashlib.sha256(canonical({'run_id': run_id, **record}).encode('utf-8')).hexdigest()
    return record


def record_current_observation(task, event):
    from agent.run_context import current_run, RunScopeError
    from agent.tool_runtime import RuntimeLimit
    from agent.run_journal import RunJournalUnavailable
    from agent.routing.state_version import StateConflict
    context = current_run()
    if context is None or context.journal is None:
        return  # Legacy/direct calls have no durable execution scope.
    context.assert_owner(task.get('user_id'), task.get('conversation_id'))
    context.checkpoint()
    try:
        result = context.journal.append_observation(context.run_id, context.user_id,
            context.conversation_id, task_id=task.get('task_id'), task_version=task.get('version'), event=event)
    except (StateConflict, RunScopeError, RuntimeLimit):
        raise
    except Exception:
        context.journal_incomplete = True
        raise RunJournalUnavailable() from None
    context.checkpoint()
    return result


def decode_observation(row):
    expected = f'{row["run_id"]}:travel:{row["kind"]}:{row["day"]}:{row["position"]}'
    if (not isinstance(row['run_id'], str) or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', row['run_id']) is None
            or row['observation_id'] != expected):
        raise ValueError('invalid observation identity')
    payload = json.loads(row['payload_json'])
    if canonical(payload) != row['payload_json']:
        raise ValueError('noncanonical observation')
    event = {'kind': row['kind'], 'day': row['day'], 'position': row['position'], 'signature': row['input_signature']}
    if row['kind'] == 'point':
        event['point'] = payload['point']
    elif row['kind'] == 'place_status':
        event.update(status=payload['status'], candidate_count=payload['candidate_count'])
    elif row['kind'] == 'leg':
        event.update(origin=payload['origin'], destination=payload['destination'], observed_at=payload['observed_at'],
                     leg={'origin': payload['origin']['id'], 'destination': payload['destination']['id'],
                          'source': payload['source'], 'status': payload['status'], 'routes': payload['routes']})
    rebuilt = encode_observation(row['task_id'], row['task_version'], event, run_id=row['run_id'])
    if rebuilt['payload_json'] != row['payload_json'] or rebuilt['payload_sha256'] != row['payload_sha256']:
        raise ValueError('observation integrity failure')
    return {key: row[key] for key in ('observation_id', 'run_id', 'task_id', 'task_version', 'kind', 'day', 'position', 'input_signature', 'payload_sha256')} | {'payload': payload}
