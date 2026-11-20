"""Conservative, I/O-free removal and reprojection of automatic candidates."""
from copy import deepcopy
from dataclasses import dataclass
import math
import time

from .journey import PLACE_SOURCE, REUSE_SECONDS, _city, _match_key, day_signature
from .proposal import ProposalError, day_constraints, parse_proposal


@dataclass(frozen=True)
class ItineraryRevision:
    model: dict
    journey: dict
    changed_days: tuple[int, ...]
    presentation_days: tuple[int, ...]
    removed_count: int


def propose_revision(work):
    """Return a copied projection or None; never resolve, rank or infer evidence."""
    task, model, journey = work.task, work.model or {}, work.journey
    invocation = work.invocation
    wiki = invocation.wiki_context
    wiki_material = bool(wiki and (not isinstance(wiki, dict)
        or wiki.get('enabled') is not False or wiki.get('context')
        or wiki.get('sources') or wiki.get('error')))
    if (work.generation != 'llm' or work.selection_only or wiki_material
            or task.get('status') != 'active' or not task.get('task_id')
            or task.get('user_id') != invocation.user_id
            or task.get('conversation_id') != invocation.conversation_id
            or type(task.get('version')) is not int or task['version'] < 1
            or journey.get('task_id') != task['task_id']
            or journey.get('task_version') != task['version']
            or journey.get('proposal_format') != 'structured'
            or model.get('proposal_error') or model.get('proposal_legacy_days')):
        return None
    coverage = journey.get('coverage') or {}
    if (coverage.get('budget_limited') or coverage.get('budget_reason')
            or coverage.get('unplanned_days') or coverage.get('reason')):
        return None
    try:
        proposal = parse_proposal(model.get('proposal'), model)
    except ProposalError:
        return None
    if len(proposal['days']) != model.get('duration_days'):
        return None
    days = {day['day']: day for day in journey.get('days', [])}
    if set(days) != {day['day'] for day in proposal['days']}:
        return None
    fresh = {(o.get('day'), o.get('place_index')) for o in journey.get('observations', [])
             if o.get('status') == 'unmatched' and o.get('candidate_count') == 0}
    user_text = '\n'.join([invocation.message, str(task.get('goal') or ''),
                           *(str(update) for update in task.get('updates') or [])])
    removals = {}
    for entry in proposal['days']:
        number, city = entry['day'], entry['city']
        day = days[number]
        if work.editing and number not in (model.get('invalidated_days') or []):
            continue
        if (day_constraints(model, number)[1]
                or (model.get('confirmed_places') or {}).get(str(number))):
            continue
        unresolved = day.get('unresolved_places') or []
        if (not unresolved or any(u.get('status') != 'unmatched'
                or u.get('candidate_alternatives') for u in unresolved)
                or any(p.get('selection_status') in ('assistant_proposed_candidate', 'user_confirmed')
                       or p.get('provenance') == 'user_confirmation'
                       or p.get('candidate_alternatives') for p in day.get('places', []))):
            continue
        names = [stop['name'] for stop in entry['stops']]
        try:
            age = time.time() - float(day.get('observed_at', 0))
        except (TypeError, ValueError):
            continue
        if (not 0 <= age <= REUSE_SECONDS or day.get('city') != city
                or day.get('requested_places') != names or day.get('unloaded_place_count')):
            continue
        indices = set()
        for missing in unresolved:
            index = missing.get('place_index')
            if (type(index) is not int or not 1 <= index <= len(names)
                    or missing.get('name') != names[index - 1]
                    or (number, index) not in fresh
                    or _match_key(names[index - 1], city) in _match_key(user_text, city)):
                break
            indices.add(index)
        else:
            # Every retained position must already have its own public evidence.
            remaining = set(range(1, len(names) + 1)) - indices
            points = day.get('places') or []
            valid = bool(remaining) and len(points) == len(remaining)
            seen = set()
            for point in points:
                index = point.get('place_index')
                if (type(index) is not int or index not in remaining or index in seen
                        or point.get('requested_name') != names[index - 1]
                        or point.get('status') != 'verified' or not point.get('id')
                        or point.get('source') != PLACE_SOURCE or not point.get('verified_at')
                        or point.get('coordinate_system') != 'gcj02'
                        or _city(point.get('city')) != _city(city)
                        or not all(type(point.get(key)) in (int, float)
                                   and math.isfinite(point[key]) for key in ('lng', 'lat'))):
                    valid = False
                    break
                seen.add(index)
            if valid and seen == remaining and len(indices) == len(unresolved):
                removals[number] = indices
    if not removals:
        return None

    revised_model, revised = deepcopy(model), deepcopy(journey)
    removed_names = []
    positions = {}
    for entry in proposal['days']:
        number = entry['day']
        if number not in removals:
            continue
        indices = removals[number]
        removed_names.extend((stop['name'], entry['city']) for index, stop in
                             enumerate(entry['stops'], 1) if index in indices)
        kept = [index for index in range(1, len(entry['stops']) + 1) if index not in indices]
        positions[number] = {old: new for new, old in enumerate(kept, 1)}
        entry['stops'] = [entry['stops'][index - 1] for index in kept]
    proposal['assumptions'] = [item for item in proposal.get('assumptions', [])
        if not any(_match_key(name, city) in _match_key(item, city) for name, city in removed_names)]
    try:
        revised_model['proposal'] = parse_proposal(proposal, revised_model)
    except ProposalError:
        return None
    proposals = {entry['day']: entry for entry in revised_model['proposal']['days']}
    for day in revised['days']:
        number = day['day']
        if number not in positions:
            continue
        mapping = positions[number]
        # Point and route payloads remain byte-for-byte data copies except positions.
        for point in day['places']:
            point['place_index'] = mapping[point['place_index']]
        day['places'].sort(key=lambda point: point['place_index'])
        adjacent = {(left['id'], right['id']) for left, right in
                    zip(day['places'], day['places'][1:])}
        day['legs'] = [leg for leg in day.get('legs', [])
                       if (leg.get('origin'), leg.get('destination')) in adjacent]
        day['unresolved_places'] = []
        day['requested_places'] = [stop['name'] for stop in proposals[number]['stops']]
        day['unloaded_leg_count'] = max(0, len(day['places']) - 1 - len(day['legs']))
        day['signature'] = day_signature(day['city'], day['requested_places'],
            revised_model.get('route_preferences'),
            (revised_model.get('confirmed_places') or {}).get(str(number)))
    observations = []
    for observation in revised.get('observations', []):
        mapping = positions.get(observation.get('day'))
        if mapping is not None:
            if observation.get('place_index') not in mapping:
                continue
            observation['place_index'] = mapping[observation['place_index']]
        observations.append(observation)
    revised['observations'] = observations
    current_days = revised['days']
    counts = dict(places_requested=sum(len(day['requested_places']) for day in current_days),
        places_verified=sum(len(day['places']) for day in current_days),
        legs_requested=sum(max(0, len(day['requested_places']) - 1) for day in current_days),
        legs_verified=sum(leg.get('status') == 'verified' for day in current_days for leg in day['legs']))
    partial = (counts['places_verified'] < counts['places_requested']
               or counts['legs_verified'] < counts['legs_requested'])
    revised['coverage'].update(**counts, partial=partial, status='partial' if partial else 'verified')
    if counts['legs_verified'] < counts['legs_requested'] and 'verified_routes' not in revised['missing_fields']:
        revised['missing_fields'].append('verified_routes')
    revised_model['journey'] = revised
    presentation_days = set(removals)
    for key, suggestion in (model.get('day_suggestions') or {}).items():
        if any(_match_key(name, city) in _match_key(str(suggestion.get('text') or ''), city)
               for name, city in removed_names) and str(key).isdigit():
            presentation_days.add(int(key))
    return ItineraryRevision(revised_model, revised, tuple(sorted(removals)),
                             tuple(sorted(presentation_days)), len(removed_names))
