"""Owned itinerary edits: interpret a turn, then apply a versioned data patch.

No geocoding, model calls, profile writes, or cross-session memory recovery.
Assistant proposals remain suggestions, separate from user travel constraints.
"""
from copy import deepcopy
import re

from .request import TravelRequest, parse_travel_request, _days

_NUM = r'[一二两三四五六七八九十\d]+'
_ORDINAL = re.compile(r'第(' + _NUM + r')(?:天|日)')


def seed_itinerary(goal):
    request = parse_travel_request(goal)
    if request.kind != 'itinerary':
        return None
    return {'schema_version': 1, 'origin': request.origin, 'origin_kind': request.origin_kind,
            'duration_days': request.days, 'base_city': request.city, 'destination_place': request.destination,
            'day_stops': {}, 'patches': [], 'day_suggestions': {},
            'evidence': {'origin': 'user_request', 'duration_days': 'user_request',
                         'base_city': 'user_request'}, 'invalidated_days': []}


def _owned_task(state, user_id, conversation_id):
    if state.get('active_domain') != 'travel':
        return None
    task = (state.get('task_envelopes') or {}).get('travel')
    if (not isinstance(task, dict) or task.get('status') != 'active'
            or task.get('user_id') != str(user_id)
            or task.get('conversation_id') != str(conversation_id)):
        return None
    return task


def _base(state, user_id, conversation_id):
    task = _owned_task(state, user_id, conversation_id)
    if not task:
        return None
    result = deepcopy(task)
    if result.get('itinerary'):
        return result
    model = seed_itinerary(task.get('goal', ''))
    if model:
        result['itinerary'] = model
        return result
    # A complete route is a new task, not an invitation to resurrect an old trip.
    if parse_travel_request(task.get('goal', '')).kind == 'route':
        return None
    decision = state.get('last_decision') or {}
    if decision.get('relation') != 'continue' or decision.get('domain') != 'travel':
        return None
    # Legacy broken goals are recovered only for this owned, active task. The
    # caller still needs an explicit bounded edit before this candidate is used.
    for message in reversed(state.get('recent') or []):
        if message.get('role') != 'user':
            continue
        goal = str(message.get('content', '')).strip()
        if (re.fullmatch(r'(?:取消|算了|不做了|不去了|停止|取消当前任务)[吧。！!\s]*', goal)
                or parse_travel_request(goal).kind == 'route'):
            return None
        model = seed_itinerary(goal)
        if model:
            # Recover assistant proposals only after the matched user goal.
            recent = state.get('recent') or []
            index = next((i for i in range(len(recent)-1, -1, -1) if recent[i].get('role') == 'user' and recent[i].get('content') == goal), -1)
            for item in recent[index+1:]:
                if item.get('role') == 'assistant':
                    save_day_suggestions(model, item.get('content', '').split('**单位距离碳排参考')[0])
                    break
            result.update(goal=goal, itinerary=model, restored_from_session_history=True)
            return result
        # The only evidence for a legacy overwritten goal is an uninterrupted
        # sequence of local edits. Unknown/new controls make recovery ambiguous.
        if not (_ORDINAL.search(goal) or '最后一天' in goal
                or re.search(r'(?:总共|总行程|改成|改为|延长到|缩短到|再玩)\s*' + _NUM + r'(?:天|日)', goal)):
            return None
    return None


def _destinations(text):
    text = re.sub(r'(?:然后|接着|之后|再)(?=去|到|回|前往)', '，', text)
    text = re.sub(r'上午|中午|下午|傍晚|晚上', '，', text)
    text = re.sub(r'后(?=返回|回到|回|去|到)', '，', text)
    places = []
    for match in re.finditer(r'(?:改成去|改为去|改去|改成|改为|前往|回到|返回|去|到|回)\s*([^，,。；;！？!?\s]+)', text):
        if re.search(r'(?:不(?:要|想|打算|再)?|取消|放弃|别)(?:再|打算|计划)?$', text[max(0, match.start()-10):match.start()]):
            continue
        place = re.split(r'游玩|玩|参观|逛|看看|住|停留|待|坐|乘|吧|然后|接着|返程', match[1])[0]
        place = place.strip('的 ：:')
        if place and 1 < len(place) <= 24 and not re.search(r'第.*天|两天后|哪里|哪儿', place) and not re.fullmatch(_NUM + r'(?:天|日)', place):
            places.append(place)
    return places


def itinerary_turn(state, text, *, user_id, conversation_id):
    """Return a scoped Demand for an itinerary edit/advisory, or leave routing alone."""
    from agent.routing.demand import Demand
    text = str(text or '').strip()
    ordinal = _ORDINAL.search(text)
    day_reference = bool(ordinal or '最后一天' in text)
    duration = re.search(r'(?:总共|总行程|行程(?:改为|改成)?|改成|改为|延长到|缩短到)\s*(' + _NUM + r')(?:天|日)', text)
    extension = re.search(r'再(?:玩|待|留)?\s*(' + _NUM + r')(?:天|日)', text)
    relative = re.search(_NUM + r'(?:天|日)后', text)
    if not (day_reference or duration or extension or relative):
        return None
    # An explicit navigation question is its own route request, even with a day
    # reference. Never store words such as '怎么走' as an itinerary destination.
    navigation = bool(re.search(r'怎么走|怎么去|如何去|导航|路线|坐公交|坐地铁', text)
                      and parse_travel_request(text).kind == 'route')
    base = _base(state, user_id, conversation_id)
    if not base:
        return None
    if navigation:
        return Demand(domain='travel', act='plan', intent='travel_planning', relation='continue',
                      message=text, evidence=text[:300], rule='itinerary_navigation')
    def reply(act, question='', rule='itinerary_edit_advisory'):
        return Demand(domain='travel', act=act, intent='unknown' if act == 'clarify' else 'advice_request',
                      relation='continue', message=text, question=question, rule=rule)
    if (re.search(r'朋友|同事|别人|他们|她们|他(?:第|打算)|她(?:第|打算)|上次|之前|如果|假如|假设|要是|合适吗|可以吗|怎么样|是否|能不能|[?？]', text)
            or re.search(r'(?:^|[，,。\s])(?:我|你|我们)?上回', text)):
        return reply('advise')
    if re.search(r'另一趟|新(?:的)?行程|重新规划|整趟|全部改|下周|下个月|明年', text):
        return None
    model = base['itinerary']
    days = model.get('duration_days')
    patch = {'base_task_id': base['task_id'], 'base_version': base.get('version', 1),
             'user_id': str(user_id), 'conversation_id': str(conversation_id)}
    if base.get('goal') != (_owned_task(state, user_id, conversation_id) or {}).get('goal'):
        patch['restored_goal'] = base['goal']
        patch['restored_suggestions'] = deepcopy(model.get('day_suggestions') or {})
    if relative:
        return reply('clarify', '你说的是行程的第几天？请按“第几天去哪里”说明，我会保留原行程。')
    if day_reference:
        referenced_days = {_days(item[1] + '天') for item in _ORDINAL.finditer(text)}
        if '最后一天' in text:
            referenced_days.add(days)
        if len(referenced_days) > 1:
            return reply('clarify', '你提到了多天的调整。请先说明要修改哪一天及地点顺序，我会保留其他天的安排。')
        day = _days(ordinal[1] + '天') if ordinal else days
        if not day or not days:
            return reply('clarify', '这次行程一共安排几天？确认总天数后，我再修改对应那一天。')
        if day > days:
            return reply('clarify', f'当前行程共{days}天，第{day}天超出范围。若要延长，请先说明总共改成几天。')
        if re.search(r'取消|删除|不去', text[:ordinal.start()] if ordinal else text) and not re.search(r'改去|改成|改为', text):
            return reply('clarify', f'第{day}天要删除哪个地点，之后保留什么安排？我会先保留原行程。')
        destinations = _destinations(text)
        if not destinations:
            return reply('clarify', f'我会保留其他天的安排。第{day}天你希望改去哪里，或保留哪些地点？')
        old = model.get('day_stops', {}).get(str(day), {}).get('stops') or ([model['base_city']] if model.get('base_city') else [])
        append = bool(re.search(r'还去|顺便|加一站|增加', text))
        stops = [*old, *destinations] if append else destinations
        # Adjacent repetitions are redundant; a later return stop is meaningful.
        stops = [place for i, place in enumerate(stops) if not i or place != stops[i-1]]
        patch.update(op='set_day_stops', day_index=day, stops=stops,
                     mode='append' if append else 'replace')
    else:
        count = _days((duration or extension)[1] + '天')
        new_days = count if duration else days + count if days and count else None
        if not new_days or not 1 <= new_days <= 90:
            return reply('clarify', '请说明这次行程总共安排几天（1至90天），我会保留已有出发安排。')
        patch.update(op='set_duration', duration_days=new_days)
    return Demand(domain='travel', act='update', intent='travel_planning', relation='continue',
                  message=text, evidence=text[:300], rule='itinerary_edit', itinerary_change=patch)


def apply_itinerary_change(task, patch):
    """Reject stale/unowned changes before modifying a copied task envelope."""
    if (patch.get('base_task_id') != task.get('task_id')
            or patch.get('base_version') != task.get('version')
            or task.get('status') != 'active'
            or any(patch.get(key) != task.get(key) for key in ('user_id', 'conversation_id'))):
        raise ValueError('stale or unowned itinerary update')
    result = deepcopy(task)
    if patch.get('restored_goal'):
        result['legacy_replaced_goal'] = result['goal']
        result['goal'] = patch['restored_goal']
        result['restored_from_session_history'] = True
    model = deepcopy(result.get('itinerary') or seed_itinerary(result['goal']))
    if not model:
        raise ValueError('itinerary base unavailable')
    if patch.get('restored_goal'):
        for key, proposal in (patch.get('restored_suggestions') or {}).items():
            if (str(key).isdigit() and 1 <= int(key) <= (model.get('duration_days') or 0)
                    and isinstance(proposal, dict) and proposal.get('source') == 'assistant_proposal'
                    and isinstance(proposal.get('text'), str)):
                model['day_suggestions'][str(key)] = {'text': proposal['text'][:5000], 'source': 'assistant_proposal'}
    if patch.get('op') == 'select_poi':
        from .selection import selected_point
        point = selected_point(task, patch.get('selection'))
        day = patch['selection']['day']
        model.setdefault('confirmed_places', {}).setdefault(str(day), {})[str(point['place_index'])] = point
        invalidated = [day]
    elif patch.get('op') == 'set_day_stops':
        day = patch.get('day_index')
        if type(day) is not int or not 1 <= day <= (model.get('duration_days') or 0):
            raise ValueError('day outside itinerary')
        stops = patch.get('stops')
        if not isinstance(stops, list) or not 1 <= len(stops) <= 12 or any(not isinstance(p, str) or not 1 < len(p) <= 24 for p in stops):
            raise ValueError('invalid itinerary stops')
        model['day_stops'][str(day)] = {'stops': list(stops), 'source': 'user_update'}
        # The following day's departure may depend on the edited overnight stop.
        invalidated = [d for d in (day, day + 1) if d <= model['duration_days']]
    elif patch.get('op') == 'set_duration':
        count = patch.get('duration_days')
        if type(count) is not int or not 1 <= count <= 90:
            raise ValueError('invalid itinerary duration')
        previous = model.get('duration_days') or 0
        model['duration_days'] = count
        model['evidence']['duration_days'] = 'user_update'
        model['day_stops'] = {k: v for k, v in model['day_stops'].items() if int(k) <= count}
        invalidated = list(range(max(1, min(previous, count)), count + 1))
    else:
        raise ValueError('unsupported itinerary change')
    for day in invalidated:
        if patch.get('op') != 'select_poi':
            model.setdefault('day_suggestions', {}).pop(str(day), None)
            model.setdefault('confirmed_places', {}).pop(str(day), None)
    if patch.get('op') != 'select_poi' and 'proposal' in model:
        model['proposal']['days'] = [entry for entry in model['proposal']['days']
            if entry['day'] not in invalidated and entry['day'] <= model['duration_days']]
        if not model['proposal']['days']:
            model['proposal'] = {'schema_version': 1, 'days': [], 'assumptions': []}
        model['proposal_legacy_days'] = [day for day in model.get('proposal_legacy_days', [])
                                        if day not in invalidated and day <= model['duration_days']]
    model['invalidated_days'] = invalidated
    model['patches'] = [*(model.get('patches') or []), deepcopy(patch)]
    result.update(itinerary=model, task_kind='itinerary')
    return result


def request_for_task(state, text, *, user_id, conversation_id):
    """Use owned merged slots for all travel execution; day navigation is separate."""
    decision = state.get('last_decision') or {}
    if decision.get('rule') in ('itinerary_navigation', 'owned_route_retry'):
        return None
    if decision.get('domain') != 'travel' or decision.get('act') not in ('plan', 'update'):
        return None
    from .state import tool_context_for_task
    request = tool_context_for_task(state, user_id=user_id, conversation_id=conversation_id)
    if not request:
        return None
    return TravelRequest(**{key: request[key] for key in
        ('kind', 'origin', 'origin_kind', 'destination', 'city', 'days', 'mode')})


def itinerary_summary(model):
    lines = [f"总行程：{model.get('duration_days') or '待确认'}天；原始出发地：{model.get('origin') or '待确认'}。"]
    if model.get('destination_place'):
        lines.append('目的地点：' + model['destination_place'] + '；所属城市：' + str(model.get('base_city') or '待地图核验') + '。')
    confirmed = []
    if model.get('trip_date'):
        confirmed.append('出发日期 ' + str(model['trip_date']))
    if model.get('trip_scope') == 'round_trip':
        confirmed.append('当天往返')
    elif model.get('trip_scope') == 'overnight':
        confirmed.append('过夜住宿')
    if model.get('accommodation_request') == 'recommend':
        confirmed.append('住宿由我挑选候选')
    elif model.get('accommodation_request'):
        confirmed.append('住宿片区 ' + str(model['accommodation_request']))
    if confirmed:
        lines.append('已确认条件：' + '；'.join(confirmed) + '。')
    for day in range(1, min(model.get('duration_days') or 1, 90) + 1):
        stops = model.get('day_stops', {}).get(str(day), {}).get('stops') or [model.get('base_city') or '待确认城市']
        lines.append(f"第{day}天：{' → '.join(stops)}。")
    return '\n'.join(lines)


def strip_evidence_footer(text):
    """Reserved application evidence is regenerated from tools, never copied from LLM text."""
    return re.split(r'(?m)^\s*(?:\*\*|#{1,4}\s*)地图与低碳交通|^\s*_本行程(?:由|基于)', str(text or ''), maxsplit=1)[0].rstrip()


def save_day_suggestions(model, text, allowed_days=None):
    """Retain only recognizable day sections, always labelled assistant proposals."""
    text = strip_evidence_footer(text)
    heading = re.compile(r'(?im)^\s*(?:#{1,4}\s*)?(?:\*\*)?(?:Day\s*(\d+)|第(' + _NUM + r')(?:天|日))[^\n]*')
    matches = list(heading.finditer(text))
    for i, match in enumerate(matches):
        day = int(match[1]) if match[1] else _days(match[2] + '天')
        if day and day <= (model.get('duration_days') or 0) and (allowed_days is None or day in allowed_days):
            body = text[match.end():matches[i+1].start() if i+1 < len(matches) else len(text)].strip()
            inline = re.sub(r'^\s*(?:#{1,4}\s*)?(?:\*\*)?(?:Day\s*\d+|第' + _NUM + r'(?:天|日))', '', match[0], flags=re.I).strip(' *#：:｜|—-')
            body = '\n'.join(part for part in (inline, body) if part)
            if body:
                model.setdefault('day_suggestions', {})[str(day)] = {'text': body[:5000], 'source': 'assistant_proposal'}


def render_itinerary_update(model, generated_text):
    affected = model.get('invalidated_days') or []
    save_day_suggestions(model, generated_text, allowed_days=affected)
    if len(affected) == 1 and generated_text and str(affected[0]) not in model['day_suggestions']:
        model['day_suggestions'][str(affected[0])] = {'text': generated_text[:5000], 'source': 'assistant_proposal'}
    lines = [f"已更新原行程，总共{model['duration_days']}天；原出发地：{model.get('origin') or '待确认'}。"]
    for day in range(1, model['duration_days'] + 1):
        stops = model['day_stops'].get(str(day), {}).get('stops') or [model.get('base_city') or '待确认城市']
        lines.append(f"\n## 第{day}天｜{' → '.join(stops)}")
        suggestion = model['day_suggestions'].get(str(day), {}).get('text')
        if suggestion:
            lines.append(suggestion)
        elif day not in affected:
            lines.append('沿用这一天先前未变更的安排。')
        else:
            lines.append('按上述地点顺序安排活动，跨城衔接优先比较公共交通；住宿与具体到达时间待确认。')
    lines.append('\n本次行程建议尚未核验景点预约、具体车次和票价。跨城后你打算当天返回，还是在新目的地住宿？')
    return '\n'.join(lines)
