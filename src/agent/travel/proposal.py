"""Untrusted model candidates become typed planning data, never map evidence."""
from copy import deepcopy
import json
import re


class ProposalError(ValueError):
    def __init__(self, code='invalid_structure'):
        self.code = code
        super().__init__('invalid structured itinerary proposal')


def looks_structured(text):
    value = str(text or '').lstrip()
    return value.startswith(('{', '[')) or bool(re.match(r'^```(?:json\b|\s*\n\s*[\[{])', value, re.I))


def day_constraints(model, day):
    from .journey import _city, _administrative_prefixes
    stops = ((model.get('day_stops') or {}).get(str(day)) or {}).get('stops') or []
    city = str(model.get('base_city') or '').strip()
    if stops and _city(stops[0]) in _administrative_prefixes():
        city, stops = stops[0], stops[1:]
    return city, stops


def _name(value):
    from .journey import _PRIVATE, _city, _administrative_prefixes
    if (not isinstance(value, str) or not 2 <= len(value.strip()) <= 60
            or any(token in value for token in ('<', '>', '\n', '\r', '://', '→', '->'))
            or _PRIVATE.search(value) or _city(value) in _administrative_prefixes()
            or re.search(r'火车站|高铁站|机场|客运站|公交站|地铁站', value)):
        raise ProposalError()
    return value.strip()


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ProposalError()
        value[key] = item
    return value


def parse_proposal(value, model, *, allowed_days=None):
    from .journey import MAX_PLACES, MAX_PLACES_PER_DAY, _city, _match_key
    if isinstance(value, str):
        if len(value) > 24000:
            raise ProposalError()
        text = re.sub(r'^```(?:json)?\s*\n|\n?```\s*$', '', value.strip(), flags=re.I)
        try:
            value = json.loads(text, object_pairs_hook=_unique_object)
        except (TypeError, ValueError):
            raise ProposalError() from None
    if (not isinstance(value, dict) or set(value) - {'schema_version', 'days', 'assumptions', 'compare_by', 'if_single'}
            or type(value.get('schema_version')) is not int or value['schema_version'] != 1):
        raise ProposalError()
    days = value.get('days')
    count = model.get('duration_days', 2)
    if type(count) is not int or not 1 <= count <= 90:
        raise ProposalError()
    if not isinstance(days, list) or not 1 <= len(days) <= MAX_PLACES:
        raise ProposalError()
    assumptions = value.get('assumptions', [])
    if (not isinstance(assumptions, list) or len(assumptions) > 8
            or any(not isinstance(item, str) or not 1 <= len(item) <= 240
                   or any(token in item for token in ('<', '>', '\n', '\r', '://')) for item in assumptions)):
        raise ProposalError()
    result, seen, total = [], set(), 0
    for entry in days:
        if not isinstance(entry, dict) or set(entry) != {'day', 'city', 'stops'}:
            raise ProposalError()
        day = entry['day']
        if (type(day) is not int or not 1 <= day <= count or day in seen
                or allowed_days is not None and day not in allowed_days):
            raise ProposalError()
        city, required = day_constraints(model, day)
        if not isinstance(entry['city'], str) or _city(entry['city']) != _city(city):
            raise ProposalError('city_constraint_mismatch' if city else 'destination_city_missing')
        stops = entry['stops']
        if not isinstance(stops, list) or not 1 <= len(stops) <= MAX_PLACES_PER_DAY:
            raise ProposalError()
        normalized, names, minutes = [], [], 0
        for stop in stops:
            if not isinstance(stop, dict) or set(stop) - {'name', 'stay_minutes'} or 'name' not in stop:
                raise ProposalError()
            name = _name(stop['name'])
            key = _match_key(name, city)
            if not key or key in names:
                raise ProposalError()
            names.append(key)
            item = {'name': name}
            if 'stay_minutes' in stop:
                stay = stop['stay_minutes']
                if type(stay) is not int or not 0 <= stay <= 1440:
                    raise ProposalError()
                minutes += stay
                item['stay_minutes'] = stay
            normalized.append(item)
        if minutes > 1440:
            raise ProposalError()
        if required:
            if names != [_match_key(_name(name), city) for name in required]:
                raise ProposalError()
            for stop, requested in zip(normalized, required):
                stop['name'] = requested
        result.append({'day': day, 'city': city, 'stops': normalized})
        seen.add(day)
        total += len(normalized)
    if total > MAX_PLACES:
        raise ProposalError()
    from .objectives import accepted, single_goal
    # Reject the optional operation list atomically without losing valid stops.
    goals = accepted(value.get('compare_by'))
    single = single_goal(value.get('if_single'), goals)
    return {**({'compare_by': goals} if goals else {}), **({'if_single': single} if single else {}),
            'schema_version': 1, 'days': sorted(result, key=lambda entry: entry['day']),
            'assumptions': deepcopy(assumptions)}


def install_proposal(model, proposal, *, allowed_days=None):
    merged = {}
    legacy_days = []
    if allowed_days is not None:
        merged = {entry['day']: deepcopy(entry) for entry in (model.get('proposal') or {}).get('days', [])
                  if entry['day'] not in allowed_days}
        legacy_days = [day for day in model.get('proposal_legacy_days', []) if day not in allowed_days]
        if 'proposal' not in model:
            from .journey import _candidate_names
            for day in range(1, (model.get('duration_days') or 2) + 1):
                if day in allowed_days:
                    continue
                saved = (model.get('day_suggestions') or {}).get(str(day), {})
                names = _candidate_names(str(saved.get('text') or ''))
                if names:
                    city, _ = day_constraints(model, day)
                    merged[day] = {'day': day, 'city': city, 'stops': [{'name': name} for name in names]}
                    legacy_days.append(day)
    merged.update({entry['day']: deepcopy(entry) for entry in proposal['days']})
    payload = {'schema_version': 1, 'days': list(merged.values()), 'assumptions': proposal['assumptions']}
    for key in ('compare_by', 'if_single'):
        if key in proposal:
            payload[key] = proposal[key]
        elif allowed_days is not None and key in (model.get('proposal') or {}):
            payload[key] = model['proposal'][key]
    normalized = parse_proposal(payload, model)
    model['proposal'] = normalized
    model['proposal_legacy_days'] = legacy_days
    model.pop('proposal_error', None)
    return normalized


def recover_requested_stops(goal, model):
    """Recover one explicit list, preserving order. Never infer POI identity."""
    from .journey import MAX_PLACES, MAX_PLACES_PER_DAY, _safe_name
    count = model.get('duration_days')
    if (type(count) is not int or not 1 <= count <= MAX_PLACES or not model.get('base_city')
            or any(model.get(k) for k in ('proposal', 'day_stops', 'confirmed_places', 'patches', 'journey'))):
        return None
    text = str(goal or '')
    if re.search(r'不|别|取消|如果|假如|或者|还是|第.+[天日]|[?？]|改为|换成|他想|她想', text):
        return None
    lists = re.findall(r'(?:^|[，,。；;！\n])\s*(?:我想去|我想参观|我计划去|想去的景点是)([\u4e00-\u9fff、]{3,100})(?=[。；;！\n]|$)', text)
    if len(lists) != 1 or '、' not in lists[0]:
        return None
    names = lists[0].split('、')
    last = re.fullmatch(r'([^和]{2,})和([^和]{2,})', names[-1])
    if last:
        names[-1:] = last.groups()
    if (not count <= len(names) <= min(MAX_PLACES, count * MAX_PLACES_PER_DAY)
            or len(set(names)) != len(names)
            or any(_safe_name(n) != n or re.search('或|酒店|住宿|附近|朋友|公司|地址|尽量|帮我|顺便|然后|家|住址|再去|小区|学校|单位|同事|可选', n) for n in names)):
        return None
    days = []
    for i in range(count):
        group = names[i * len(names) // count:(i + 1) * len(names) // count]
        days.append({'day': i + 1, 'city': model['base_city'], 'stops': [{'name': n} for n in group]})
    try:
        return parse_proposal({'schema_version': 1, 'days': days,
                               'assumptions': ['按你列出的顺序分配到各天，分日安排待确认。']}, model)
    except ProposalError:
        return None


def execution_days(model):
    if 'proposal' not in model:
        return None
    if (isinstance(model['proposal'], dict) and type(model['proposal'].get('schema_version')) is int
            and model['proposal'] == {'schema_version': 1, 'days': [], 'assumptions': []}):
        return {}
    return {entry['day']: entry for entry in parse_proposal(model['proposal'], model)['days']}


def render_proposal(proposal, day_count):
    def display(value):
        return re.sub(r'([\\`*_{}\[\]()#+.!|>~-])', r'\\\1', value)
    days = {entry['day']: entry for entry in proposal.get('days', [])}
    lines = []
    for day in range(1, day_count + 1):
        entry = days.get(day)
        lines.append('## 第' + str(day) + '天')
        if entry is None:
            lines.append('这一天尚待补充候选地点。')
            continue
        lines.append('- 地点：' + ' → '.join(display(stop['name']) for stop in entry['stops']))
        for stop in entry['stops']:
            if 'stay_minutes' in stop:
                lines.append('- ' + display(stop['name']) + '：建议停留' + str(stop['stay_minutes']) + '分钟。')
    if proposal.get('assumptions'):
        lines.append('\n规划假设（待确认）：')
        lines.extend('- ' + display(item) for item in proposal['assumptions'])
    return '\n'.join(lines)
