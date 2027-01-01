"""Deterministic single-agent checks before an itinerary can be called complete."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ItineraryCheck:
    problems: tuple[str, ...]
    evidence: dict


def check_itinerary(task: dict, model: dict, journey: dict) -> ItineraryCheck:
    """Check ownership, coverage and verified adjacent-road attribution.

    This check never upgrades a proposed place to a confirmed place. A complete
    result means only that the bounded public itinerary evidence is coherent.
    """
    problems: list[str] = []
    task = task if isinstance(task, dict) else {}
    model = model if isinstance(model, dict) else {}
    journey = journey if isinstance(journey, dict) else {}
    coverage = journey.get('coverage') if isinstance(journey.get('coverage'), dict) else {}
    expected_id, expected_version = task.get('task_id'), task.get('version')
    if isinstance(expected_id, str) and expected_id and type(expected_version) is int:
        if journey.get('task_id') != expected_id or journey.get('task_version') != expected_version:
            problems.append('stale_task_evidence')
    requested_days = model.get('duration_days')
    days = journey.get('days')
    if not isinstance(days, list):
        days = []
        problems.append('invalid_day_sequence')
    day_numbers = [day.get('day') if isinstance(day, dict) else None for day in days]
    if (type(requested_days) is int and 1 <= requested_days <= 90
            and day_numbers != list(range(1, requested_days + 1))):
        problems.append('invalid_day_sequence')
    count_fields = ('places_requested', 'places_verified', 'legs_requested', 'legs_verified')
    counts = {key: coverage.get(key) for key in count_fields}
    if (any(type(value) is not int or value < 0 for value in counts.values())
            or (all(type(value) is int for value in counts.values()) and
                (counts['places_verified'] > counts['places_requested'] or
                 counts['legs_verified'] > counts['legs_requested']))):
        problems.append('invalid_coverage_counts')
    actual_places = actual_legs = 0
    for day in days:
        if not isinstance(day, dict):
            problems.append('invalid_day_sequence')
            continue
        places = day.get('places')
        legs = day.get('legs')
        if not isinstance(places, list) or not isinstance(legs, list):
            problems.append('invalid_day_evidence')
            continue
        verified = {place.get('id'): place for place in places
                    if isinstance(place, dict) and place.get('status') == 'verified'
                    and isinstance(place.get('id'), str) and place.get('id')}
        actual_places += len(verified)
        for leg in legs:
            if not isinstance(leg, dict):
                problems.append('invalid_leg_evidence')
                continue
            if leg.get('status') != 'verified':
                continue
            origin, destination = verified.get(leg.get('origin')), verified.get(leg.get('destination'))
            if origin is None or destination is None or origin is destination:
                problems.append('unattributed_verified_leg')
                continue
            first, second = origin.get('place_index'), destination.get('place_index')
            if type(first) is int and type(second) is int and second != first + 1:
                problems.append('nonadjacent_verified_leg')
                continue
            actual_legs += 1
    if (type(counts['places_verified']) is int and counts['places_verified'] != actual_places or
            type(counts['legs_verified']) is int and counts['legs_verified'] != actual_legs):
        problems.append('coverage_evidence_mismatch')
    return ItineraryCheck(tuple(dict.fromkeys(problems)), {
        'requested_days': requested_days if type(requested_days) is int else None,
        'observed_days': len(days), 'places_verified': actual_places,
        'legs_verified': actual_legs, 'task_version': expected_version if type(expected_version) is int else None,
    })


def expected_choice_wait(journey, problems):
    """Only unresolved user choices may defer road coverage without failing the turn."""
    if not isinstance(journey, dict) or not isinstance(problems, (list, tuple)):
        return False
    stage = journey.get('choice_stage')
    if stage == 'stop':
        from .operation import stop_operation
        operation = stop_operation(journey)
        if not operation or operation['action'] != 'confirm_stop':
            return False
    coverage = journey.get('coverage')
    progress = journey.get('choice_progress')
    arrival = journey.get('arrival_plan') or {}
    if (stage not in ('stop', 'hotel') or not isinstance(coverage, dict)
            or not isinstance(progress, dict) or not isinstance(arrival, dict)
            or (arrival and arrival.get('status') not in ('verified', 'refresh_on_confirm'))
            or coverage.get('budget_limited') is not False or coverage.get('budget_reason')
            or coverage.get('unplanned_days') != 0
            or any(code != 'unverified_places' for code in problems)):
        return False
    total, count, remaining = (progress.get(k) for k in ('total', 'confirmed', 'remaining'))
    verified = coverage.get('places_verified')
    if (any(type(v) is not int or v < 0 for v in (total, count, remaining, verified))
            or not total or total != coverage.get('places_requested') or not count <= verified <= total
            or count + remaining != total or (stage == 'stop') != (remaining > 0)
            or (stage == 'hotel' and not journey.get('hotels'))):
        return False
    days = journey.get('days')
    if not isinstance(days, list) or not days:
        return False
    missing = 0
    for day in days:
        if not isinstance(day, dict) or not isinstance(day.get('unresolved_places'), list):
            return False
        for place in day['unresolved_places']:
            if not isinstance(place, dict) or place.get('status') not in ('ambiguous', 'unmatched'):
                return False
            missing += 1
    return verified + missing == total and bool(missing) == bool(problems)


def plan_snapshot(check: ItineraryCheck, validation, journey: dict) -> dict:
    """A compact, inspectable plan with dependencies and actual terminal state."""
    from agent.travel.selection import first_pending_stop

    coverage = journey.get('coverage') or {}
    problems = list(validation.problems)
    verified = not check.problems and validation.status == 'complete'
    pending = first_pending_stop(journey)
    blocked = pending and 'no_selectable_stop' in problems
    waiting = pending or journey.get('choice_stage')
    steps = [
        {'step': 'resolve_task', 'depends_on': [], 'status': 'complete',
         'evidence': {'task_version': check.evidence['task_version']}},
        {'step': 'propose_public_stops', 'depends_on': ['resolve_task'],
         'status': 'partial' if 'invalid_proposal' in problems else 'complete'},
        {'step': 'verify_places_and_legs', 'depends_on': ['propose_public_stops'],
         'status': 'complete' if verified else 'partial',
         'evidence': {key: coverage.get(key) for key in
                      ('places_requested', 'places_verified', 'legs_requested', 'legs_verified')}},
        {'step': 'check_constraints', 'depends_on': ['verify_places_and_legs'],
         'status': 'complete' if verified else 'partial', 'problems': problems},
        {'step': 'deliver', 'depends_on': ['check_constraints'],
         'status': 'partial' if blocked else 'waiting_user' if waiting else 'complete' if verified else 'partial',
         'problems': ['no_selectable_stop'] if blocked else ['unconfirmed_stop'] if pending else [str(waiting)] if waiting else []},
    ]
    return {'schema_version': 1, 'status': validation.status, 'scope': validation.scope,
            'steps': steps, 'problems': problems, 'evidence': check.evidence,
            'user_confirmation': {'status': 'unavailable' if blocked else 'pending',
                                  'day': pending.get('day'), 'place_index': pending.get('place_index')}
                                 if pending else {'status': 'pending', 'stage': waiting} if waiting else {'status': 'none_pending'}}
