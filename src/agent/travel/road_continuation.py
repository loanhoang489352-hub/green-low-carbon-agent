"""Explicit, bounded road completion over an unchanged owned public itinerary.

Locators authorize no reads by themselves.  Resolve the source in one read-only
transaction, then query only the missing original adjacent roads in a new Run.
"""
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
import time

from . import journey
from .observations import canonical, public_leg, public_point, ROUTE_SOURCE
from .proposal import parse_proposal, day_constraints
from .public_plan import (encode_snapshot, load_acquisitions, project_task,
                          read_snapshot_in_transaction)
from .public_plan_reference import normalize_reference, reference_from_snapshot
from .mode_constraint import normalize_mode, routes_match_mode


ACTION_TYPE = 'travel_roads_continue'
CONTINUE_MESSAGE = '补查当前行程未核验的公共路段'
_TERMINAL = {'done', 'partial', 'failed', 'cancelled', 'conflicted', 'interrupted'}


class RoadContinuationRejected(ValueError):
    def __init__(self):
        super().__init__('当前方案已更新或不符合补查条件，请使用本会话最新的公共行程方案。')


def normalize_action(action):
    try:
        if (not isinstance(action, dict) or set(action) != {'type', 'reference'}
                or action['type'] != ACTION_TYPE):
            raise ValueError()
        return {'type': ACTION_TYPE, 'reference': normalize_reference(action['reference'])}
    except (ValueError, TypeError, KeyError):
        raise RoadContinuationRejected() from None


def _prepared(model):
    """Validate the frozen proposal and return original positional road slots."""
    if (not isinstance(model, dict) or model.get('proposal_error')
            or model.get('proposal_legacy_days')
            or model.get('route_preferences') is not None and not isinstance(model['route_preferences'], dict)
            or model.get('confirmed_places') is not None and not isinstance(model['confirmed_places'], dict)):
        raise ValueError('structured continuation required')
    mode = normalize_mode((model.get('route_preferences') or {}).get('mode', 'all'))
    proposal = parse_proposal(model.get('proposal'), model)
    if canonical(proposal) != canonical(model['proposal']):
        raise ValueError('noncanonical frozen proposal')
    count = model.get('duration_days')
    if [day['day'] for day in proposal['days']] != list(range(1, count + 1)):
        raise ValueError('incomplete frozen proposal')
    previous = model.get('journey')
    if (not isinstance(previous, dict) or type(previous.get('schema_version')) is not int
            or previous['schema_version'] != 1 or previous.get('proposal_format') != 'structured'
            or not isinstance(previous.get('task_id'), str)
            or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', previous['task_id']) is None
            or type(previous.get('task_version')) is not int or previous['task_version'] < 1):
        raise ValueError('unbound public journey')
    days = previous.get('days')
    if (not isinstance(days, list) or len(days) != count
            or any(not isinstance(day, dict) for day in days)
            or [day.get('day') for day in days] != list(range(1, count + 1))
            or any(type(day.get('day')) is not int for day in days)):
        raise ValueError('incomplete public days')
    slots, point_count, leg_count, verified_count, missing_count = [], 0, 0, 0, 0
    now = time.time()
    for proposed, day in zip(proposal['days'], days):
        number = proposed['day']
        names = [stop['name'] for stop in proposed['stops']]
        city = str(day_constraints(model, number)[0]).strip()
        observed = day.get('observed_at')
        if (type(observed) not in (int, float) or not math.isfinite(observed)
                or not 0 <= now - observed <= journey.REUSE_SECONDS
                or day.get('city') != city or day.get('requested_places') != names
                or day.get('unresolved_places') != []
                or type(day.get('unloaded_place_count', 0)) is not int
                or day.get('unloaded_place_count', 0) != 0
                or day.get('signature') != journey.day_signature(city, names,
                    model.get('route_preferences'),
                    (model.get('confirmed_places') or {}).get(str(number)))):
            raise ValueError('changed, expired or incomplete public day')
        points = day.get('places')
        if not isinstance(points, list) or len(points) != len(names):
            raise ValueError('missing public points')
        ordered = {}
        for point in points:
            position = point.get('place_index') if isinstance(point, dict) else None
            if (type(position) is not int or not 1 <= position <= len(names)
                    or position in ordered or point.get('requested_name') != names[position - 1]
                    or journey._city(point.get('city')) != journey._city(city) or point.get('candidate_alternatives')
                    or point.get('selection_status') == 'assistant_proposed_candidate'):
                raise ValueError('unconfirmed or nonpositional public point')
            public_point(point)
            ordered[position] = point
        adjacent = [(ordered[index], ordered[index + 1]) for index in range(1, len(names))]
        if any(origin['id'] == destination['id'] for origin, destination in adjacent):
            raise ValueError('identical adjacent endpoints')
        originals = day.get('legs')
        if not isinstance(originals, list) or len(originals) > len(adjacent):
            raise ValueError('invalid original roads')
        roads = {}
        for leg in originals:
            if not isinstance(leg, dict):
                raise ValueError('invalid original road')
            matches = [index for index, (origin, destination) in enumerate(adjacent, 1)
                       if leg.get('origin') == origin['id'] and leg.get('destination') == destination['id']]
            if len(matches) != 1 or matches[0] in roads:
                raise ValueError('road outside original adjacency')
            position = matches[0]
            if leg.get('status') in ('verified', 'unavailable'):
                public_leg(leg, *adjacent[position - 1])
                if leg['status'] == 'verified' and not routes_match_mode(leg['routes'], mode):
                    raise ValueError('original road violates frozen mode')
            elif leg.get('status') != 'not_loaded' or leg.get('routes') != []:
                raise ValueError('invalid original road status')
            roads[position] = leg
        missing = sum((roads.get(index) or {}).get('status') != 'verified'
                      for index in range(1, len(adjacent) + 1))
        slots.append((day, adjacent, roads))
        point_count += len(points)
        leg_count += len(adjacent)
        verified_count += len(adjacent) - missing
        missing_count += missing
    coverage = previous.get('coverage')
    expected = {'places_requested': point_count, 'places_verified': point_count,
                'legs_requested': leg_count, 'legs_verified': verified_count, 'unplanned_days': 0}
    if (not isinstance(coverage, dict)
            or any(type(coverage.get(key)) is not int or coverage[key] != value
                   for key, value in expected.items())
            or point_count > journey.MAX_PLACES or leg_count > journey.MAX_LEGS
            or missing_count == 0):
        raise ValueError('unsupported public continuation coverage')
    return previous, slots, point_count, leg_count


def resolve_continuation(db_path, user_id, conversation_id, reference, expected_revision=None):
    """Resolve an exact current owned source without initializing or writing storage."""
    try:
        reference = normalize_reference(reference)
        if (not isinstance(user_id, str) or not user_id
                or not isinstance(conversation_id, str)
                or re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', conversation_id) is None
                or expected_revision is not None and
                (type(expected_revision) is not int or expected_revision < 0)):
            raise ValueError('invalid continuation scope')
        path = Path(db_path)
        if not path.is_file():
            raise ValueError('continuation source unavailable')
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA query_only=ON')
            conn.execute('BEGIN')
            row = conn.execute('SELECT state,revision FROM dialogue_state WHERE user_id=? AND conversation_id=?',
                               (user_id, conversation_id)).fetchone()
            if (row is None or type(row['revision']) is not int or row['revision'] < 1
                    or expected_revision is not None and row['revision'] != expected_revision):
                raise ValueError('outdated state revision')
            state = json.loads(row['state'])
            task = (state.get('task_envelopes') or {}).get('travel') or {}
            if (state.get('active_domain') != 'travel' or task.get('status') != 'active'
                    or task.get('user_id') != user_id or task.get('conversation_id') != conversation_id
                    or task.get('task_id') != reference['task_id']
                    or type(task.get('version')) is not int or task['version'] != reference['task_version']):
                raise ValueError('outdated owned travel task')
            owner = conn.execute('SELECT status FROM agent_runs WHERE run_id=? AND user_id=? AND conversation_id=?',
                                 (reference['run_id'], user_id, conversation_id)).fetchone()
            if owner is None or owner['status'] not in _TERMINAL:
                raise ValueError('source run is not owned terminal execution')
            snapshot = read_snapshot_in_transaction(conn, reference['run_id'], owner['status'])
            if snapshot is None or reference_from_snapshot(snapshot) != reference:
                raise ValueError('public source reference mismatch')
            later = conn.execute('SELECT 1 FROM agent_public_plan_snapshots s JOIN agent_runs r ON r.run_id=s.run_id '
                'WHERE r.user_id=? AND r.conversation_id=? AND s.task_id=? AND s.task_version=? '
                'AND s.state_revision>=? AND s.snapshot_id<>? LIMIT 1',
                (user_id, conversation_id, reference['task_id'], reference['task_version'],
                 reference['state_revision'], reference['snapshot_id'])).fetchone()
            if later is not None:
                raise ValueError('newer public final exists')
            acquisitions = load_acquisitions(conn, reference['run_id'],
                [item['observation_id'] for item in snapshot['payload']['acquisitions_for_task_version']])
            current = encode_snapshot(reference['run_id'], task['task_id'], task['version'],
                reference['state_revision'], project_task(task, acquisitions, reference['run_id']))
            if reference_from_snapshot(current) != reference:
                raise ValueError('current public task changed')
            model = task.get('itinerary')
            previous, _, _, _ = _prepared(model)
            if previous['task_id'] != task['task_id'] or previous['task_version'] != task['version']:
                raise ValueError('current journey binding changed')
            copied = deepcopy(task)
            return {'task': copied, 'model': deepcopy(copied['itinerary']), 'reference': dict(reference)}
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, OverflowError,
            AttributeError, RecursionError, UnicodeError):
        raise RoadContinuationRejected() from None


def _checkpoint(cancelled):
    from agent.run_context import checkpoint_current_run
    from agent.trace import JobCancelled
    checkpoint_current_run()
    if cancelled is not None and cancelled.is_set():
        raise JobCancelled()


def continue_journey(model, *, cancelled=None, on_evidence=None):
    """Keep frozen points/verified roads, querying only original missing roads."""
    from agent.trace import JobCancelled
    from agent.provider_runtime import RUN_STOP_ERRORS
    from agent.routing.state_version import StateConflict
    _checkpoint(cancelled)
    try:
        previous, slots, point_count, required = _prepared(model)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError):
        raise RoadContinuationRejected() from None
    result = deepcopy(previous)
    result['observations'] = []  # No point lookup happened in this Run.
    budget = journey._Budget(cancelled)
    reused = new = queried = 0
    limited = False
    complete_days = 0
    for output_day, (source_day, adjacent, roads) in zip(result['days'], slots):
        output_day['legs'] = []
        output_day['unloaded_leg_count'] = 0
        if len(roads) == len(adjacent) and all(leg['status'] == 'verified' for leg in roads.values()):
            complete_days += 1
        for position, (origin, destination) in enumerate(adjacent, 1):
            _checkpoint(cancelled)
            original = roads.get(position)
            if original is not None and original['status'] == 'verified':
                output_day['legs'].append(deepcopy(original))
                reused += 1
                continue
            leg = {'origin': origin['id'], 'destination': destination['id'],
                   'routes': [], 'recommended': None, 'status': 'not_loaded'}
            acquired = False
            try:
                budget.check()
                queried += 1
                mode = (model.get('route_preferences') or {}).get('mode', 'all')
                leg = journey._route(origin, destination, source_day['city'], budget, mode=mode)
                _checkpoint(cancelled)
                public_leg(leg, origin, destination)
                acquired = True
            except journey._StopBatch:
                limited = True
            except (JobCancelled, StateConflict, *RUN_STOP_ERRORS):
                raise
            except Exception:
                _checkpoint(cancelled)
                leg = {'origin': origin['id'], 'destination': destination['id'], 'routes': [],
                       'recommended': None, 'status': 'unavailable', 'source': ROUTE_SOURCE,
                       'error_code': 'ROUTE_UNAVAILABLE'}
            _checkpoint(cancelled)
            output_day['legs'].append(deepcopy(leg))
            if leg.get('status') == 'verified':
                new += 1
            if acquired and on_evidence is not None:
                on_evidence({'kind': 'leg', 'day': source_day['day'], 'position': position,
                    'signature': source_day['signature'], 'origin': deepcopy(origin),
                    'destination': deepcopy(destination), 'leg': deepcopy(leg),
                    'observed_at': datetime.now(timezone.utc).isoformat()})
                _checkpoint(cancelled)
    verified = reused + new
    partial = verified < required or limited or bool(budget.reason)
    missing = [field for field in result.get('missing_fields', []) if field != 'verified_routes']
    if verified < required:
        missing.append('verified_routes')
    result['missing_fields'] = missing
    result['coverage'] = {'places_requested': point_count, 'places_verified': point_count,
        'legs_requested': required, 'legs_verified': verified, 'reused_days': complete_days,
        'http_calls': budget.calls, 'budget_limited': limited or bool(budget.reason),
        'budget_reason': budget.reason, 'partial': partial, 'unplanned_days': 0,
        'status': 'partial' if partial else 'verified',
        'scope': (previous.get('coverage') or {}).get('scope',
            '仅已标示公共景点及相邻段；不含私人起点、酒店、入城或返程全程核算'),
        'reused_places': point_count, 'reused_legs': reused, 'new_legs': new, 'queried_legs': queried}
    _checkpoint(cancelled)
    return result
