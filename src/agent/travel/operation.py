"""Public pending-stop projection. Selection still validates the live task at commit."""
from .selection import first_pending_stop, selected_point


def stop_operation(journey):
    """Describe only the next legal operation, without IDs, coordinates or addresses."""
    from .journey import _safe_name

    pending = first_pending_stop(journey)
    if not pending:
        return None
    number, index = pending['day'], pending['place_index']
    day = next(d for d in journey['days'] if d.get('day') == number)
    names = day.get('requested_places') or []
    records = [*(day.get('places') or []), *(day.get('unresolved_places') or [])]
    row = next((p for p in records if p.get('place_index') == index), {})
    name = names[index - 1] if 1 <= index <= len(names) else row.get('requested_name') or row.get('name')
    target = _safe_name(name) or ''
    confirmed = [safe for d in journey['days'] for p in d.get('places') or []
                 if p.get('selection_status') == 'user_confirmed' and p.get('status') == 'verified'
                 and (safe := _safe_name(p.get('name')))]
    task_id, version = journey.get('task_id'), journey.get('task_version')
    choices = set()
    if task_id and type(version) is int:
        # Reuse the full provider contract, including age and city, to avoid
        # advertising a confirmation that selected_point would reject.
        task = dict(status='active', task_id=task_id, version=version, itinerary={'journey': journey})
        for point in [row, *(row.get('candidate_alternatives') or [])]:
            if not isinstance(point, dict) or not isinstance(point.get('id'), str):
                continue
            try:
                selected_point(task, dict(pending, type='travel_place', task_id=task_id,
                                          task_version=version, poi_id=point['id']))
            except (TypeError, ValueError):
                continue
            choices.add(point['id'])
    status = row.get('status')
    if status not in {'verified', 'unmatched', 'ambiguous', 'provider_not_configured',
                      'provider_unavailable', 'not_loaded', 'city_required'}:
        status = 'not_loaded'
    return dict(pending, target_name=target, status=status, candidate_count=len(choices),
                confirmed_names=confirmed[:8],
                action='confirm_stop' if choices else 'verify_stop' if target else 'supply_stop_name')
