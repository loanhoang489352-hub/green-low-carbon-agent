"""Bounded proposed stays and public route minima, never full-trip feasibility."""
from fractions import Fraction
import hashlib
import re

from .observations import canonical, public_leg, public_point
from .proposal import ProposalError, day_constraints, parse_proposal
from .mode_constraint import normalize_mode, routes_match_mode
from .journey import day_signature, _city, _match_key


SCOPE = 'suggested_stays_and_retained_public_adjacent_route_minima'
DAY_MINUTES = 24 * 60


def _empty(status, reason):
    return {'schema_version': 1, 'scope': SCOPE, 'status': status, 'reason': reason,
            'day_limit_minutes': DAY_MINUTES, 'full_trip_feasible': None, 'days': []}


def _day(entry, model, value):
    names = [stop['name'] for stop in entry['stops']]
    expected = max(0, len(names)-1)
    points, normalized, minima, reasons = {}, {}, [], []
    mode = normalize_mode((model.get('route_preferences') or {}).get('mode', 'all'))
    city = str(day_constraints(model, entry['day'])[0]).strip()
    confirmed = (model.get('confirmed_places') or {}).get(str(entry['day'])) or {}
    signature = day_signature(city, names, model.get('route_preferences'), confirmed)
    valid = (isinstance(value, dict) and value.get('city') == city
             and value.get('requested_places') == names and value.get('signature') == signature
             and isinstance(value.get('places'), list) and len(value['places']) <= len(names)
             and isinstance(value.get('legs'), list) and len(value['legs']) <= expected)
    source = {'day': entry['day'], 'status': 'unavailable'}
    if valid:
        for point in value['places']:
            try:
                position = point['place_index']
                if (type(position) is not int or not 1 <= position <= len(names)
                        or position in points or point.get('requested_name') != names[position-1]
                        or _city(point.get('city')) != _city(entry['city'])):
                    raise ValueError('invalid time-bound position')
                normalized[position] = public_point(point)
                if any(saved['id'] == point['id'] for saved in points.values()):
                    raise ValueError('duplicate time-bound place identity')
                points[position] = point
            except (ValueError, TypeError, KeyError, OverflowError):
                valid = False
                break
    if valid:
        source = {'day': entry['day'], 'signature': signature,
                  'places': [{'position': p, 'point': normalized[p]} for p in sorted(points)], 'legs': []}
        matched = set()
        for position in range(1, len(names)):
            if position not in points or position+1 not in points:
                continue
            origin, destination = points[position], points[position+1]
            candidates = [(index, leg) for index, leg in enumerate(value['legs'])
                if isinstance(leg, dict) and leg.get('origin') == origin['id']
                and leg.get('destination') == destination['id']]
            if len(candidates) != 1:
                continue
            index, leg = candidates[0]
            if index in matched:
                continue
            matched.add(index)
            try:
                public = public_leg(leg, origin, destination)
                if (public['status'] != 'verified' or not public['routes']
                        or not routes_match_mode(public['routes'], mode)):
                    continue
            except (ValueError, TypeError, KeyError, OverflowError):
                continue
            duration = min((route['duration_min'] for route in public['routes']), key=lambda x: Fraction(str(x)))
            minima.append({'position': position, 'duration_min': duration})
            source['legs'].append({'position': position, 'leg': public})
    else:
        points = {}
        reasons.append('day_evidence_mismatch')
    # A suggestion belongs to the proposed venue, not to the slot number.
    # Even when roads are unavailable, a saved replacement invalidates its old stay.
    stays = []
    for position, stop in enumerate(entry['stops'], 1):
        if 'stay_minutes' not in stop:
            continue
        point = points.get(position) or {}
        selected = confirmed.get(str(position)) or {}
        if any(_match_key(p.get('name'), city) != _match_key(stop['name'], city)
               for p in (point, selected) if p):
            continue
        stays.append(stop['stay_minutes'])
    known_stay = sum(stays)
    if len(stays) != len(names): reasons.append('stay_duration_missing')
    if len(points) != len(names): reasons.append('places_unverified')
    if len(minima) != expected: reasons.append('adjacent_duration_missing')
    route_sum = sum((Fraction(str(item['duration_min'])) for item in minima), Fraction(0))
    total = Fraction(known_stay) + route_sum
    status = 'exceeds_day' if total > DAY_MINUTES else 'unknown' if reasons else 'not_excluded'
    record = {'day': entry['day'], 'status': status, 'reasons': reasons,
              'stops_expected': len(names), 'stays_known': len(stays), 'places_verified': len(points),
              'legs_expected': expected, 'legs_known': len(minima), 'leg_minima': minima,
              'known_suggested_stay_minutes': known_stay,
              'known_route_minimum_minutes': float(route_sum), 'known_lower_bound_minutes': float(total)}
    return record, source


def assess_time_bound(task, model, journey):
    if not isinstance(model, dict) or 'proposal' not in model:
        return _empty('not_assessed', 'legacy_or_missing_structured_proposal')
    if model.get('proposal_legacy_days'):
        return _empty('not_assessed', 'mixed_legacy_days')
    if (not isinstance(task, dict) or not isinstance(task.get('task_id'), str)
            or re.fullmatch(r'[A-Za-z0-9_-]{1,80}', task['task_id']) is None
            or type(task.get('version')) is not int or task['version'] < 1):
        return _empty('unknown', 'task_binding_invalid')
    result = {**_empty('unknown', 'evidence_incomplete'), 'task_id': task['task_id'], 'task_version': task['version']}
    if (not isinstance(journey, dict) or type(journey.get('schema_version')) is not int
            or journey['schema_version'] != 1 or journey.get('proposal_format') != 'structured'
            or journey.get('task_id') != task['task_id']
            or type(journey.get('task_version')) is not int or journey['task_version'] != task['version']):
        return {**result, 'reason': 'journey_binding_or_schema_mismatch'}
    try:
        if model.get('proposal_error'): raise ProposalError()
        proposal = parse_proposal(model['proposal'], model)
        result['days_expected'] = model['duration_days']
        raw_days = journey.get('days')
        if not isinstance(raw_days, list) or len(raw_days) > 90:
            raise ValueError('invalid bounded days')
        days = {}
        for day in raw_days:
            if (not isinstance(day, dict) or type(day.get('day')) is not int
                    or not 1 <= day['day'] <= model['duration_days'] or day['day'] in days):
                raise ValueError('invalid bounded day')
            days[day['day']] = day
        sources = []
        for entry in proposal['days']:
            record, source = _day(entry, model, days.get(entry['day']))
            result['days'].append(record)
            sources.append(source)
        if any(day['status'] == 'exceeds_day' for day in result['days']):
            result.update(status='exceeds_day', reason='public_day_time_exceeded')
        elif (len(proposal['days']) == model['duration_days']
              and all(day['status'] == 'not_excluded' for day in result['days'])):
            result.update(status='not_excluded', reason='not_excluded_by_known_time_only')
        result['input_sha256'] = hashlib.sha256(canonical({'task_id': task['task_id'],
            'task_version': task['version'], 'duration_days': model['duration_days'],
            'proposal': proposal, 'mode': normalize_mode(
                (model.get('route_preferences') or {}).get('mode', 'all')), 'public_evidence': sources}).encode('utf-8')).hexdigest()
        return result
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
        return {**result, 'status': 'unknown', 'reason': 'invalid_structured_time_evidence', 'days': []}


def render_time_bound(record):
    if record['status'] == 'not_assessed':
        return ''
    lines = ['\n\n**日程时间核对**']
    for day in record['days']:
        parts = [f"有停留建议的地点 {day['stays_known']}/{day['stops_expected']} 处"]
        if day['stays_known']:
            parts[-1] += f"，合计{day['known_suggested_stay_minutes']}分钟"
        if day['legs_expected']:
            parts.append(f"已核验交通 {day['legs_known']}/{day['legs_expected']} 段")
            if day['legs_known']:
                parts[-1] += f"，逐段取最快约{day['known_route_minimum_minutes']:g}分钟"
        if day['status'] == 'exceeds_day':
            parts.append('停留与交通合计已超过24小时，请减少停留或拆分日程')
        elif day['status'] == 'not_excluded':
            parts.append(f"当前已知时间下界约{day['known_lower_bound_minutes']:g}分钟，未超24小时")
        elif day['stays_known'] < day['stops_expected']:
            parts.append(f"另有{day['stops_expected'] - day['stays_known']}处需预留游览时间")
        lines.append(f"第{day['day']}天 · " + "。".join(parts) + "。")
    if record['status'] == 'unknown' or any(day['status'] == 'unknown' for day in record['days']):
        lines.append('全天时间尚未核实：部分日序、地点、停留时长或相邻交通时长仍未知。')
    lines.append('仅核对结构化停留信息与已取得相邻公共路段的估计时间下界；不含接驳、酒店、排队和休息。未超限不代表全天可执行，开放、预约及实际班次仍待核实。')
    return '\n'.join(lines)
