"""Conversation-owned travel slots. No model, retrieval, network or profile writes."""
from copy import deepcopy
import re

from .request import TravelRequest, parse_travel_request, normalize_city, _clean_place, _origin_kind, _preferred_mode

MODES = {'all', 'transit', 'cycling', 'walking', 'driving'}
KINDS = {'route', 'itinerary'}
ORIGIN_KINDS = {'place', 'current', 'home', 'missing'}
_MODE = {'公交': 'transit', '地铁': 'transit', '公共交通': 'transit', '步行': 'walking',
         '走路': 'walking', '骑行': 'cycling', '骑车': 'cycling', '自驾': 'driving', '开车': 'driving'}


def noncommittal(text):
    """Quoted, hypothetical, historical and third-party text never changes slots."""
    return bool(re.search(r'如果|假如|假设|要是|朋友|同事|别人|他们|她们|他(?:打算|想|要|从)|她(?:打算|想|要|从)|'
                          r'上次|(?<!晚)上回|之前|你还记得|我说过|[“”「」"]|不(?:想|打算|准备|要)从|别从', str(text or '')))


def explicit_new(text):
    text = str(text or '')
    if re.search(r'另一趟|另(?:开|一)(?:个|次|趟)?|新(?:的)?(?:路线|行程|旅行)', text):
        return True
    if _itinerary_city_patch(text):
        return False
    request = parse_travel_request(text)
    # Fully specified navigation is an independent route, including inside a trip.
    return bool((request.kind == 'route' and request.origin and request.destination)
                or (request.kind == 'itinerary' and request.city and request.days))


def _itinerary_city_patch(text):
    if noncommittal(text) or re.search(r'第[一二两三四五六七八九十\d]+(?:天|日)|最后一天|首日|次日|可能|也许|考虑|可以吗|怎么样|是否|能不能|[?？]', text):
        return {}
    replacement = re.search(r'不(?:打算|准备|想|要|再)?去[^，,。；;！？!?\n]{2,16}?了\s*[，,。；;]?\s*'
                            r'(?:我|我们)?(?:打算去|准备去|想去|要去|改去|改到|换到)\s*'
                            r'([^，,。；;！？!?\n]{2,24})', text)
    target = re.search(r'(?:目的地|终点)(?:改为|改成|换成|是|为|设为|[：:])\s*([^，,。；;！？!?\n]{1,60})|'
                       r'(?:改去|改到|换到)\s*([^，,。；;！？!?\n]{1,60})', text)
    if not replacement and (not target or re.search(r'不|别|取消', text[:target.start()])):
        return {}
    if not replacement and target[2]:
        # “改到/换到” may introduce a date, duration or departure station. A
        # destination change is destructive: it drops all confirmed stop data.
        from .intake import _DATE_TOKENS
        if (re.search(r'(?:日期|时间|出发日|出发地|起点|住宿|酒店|天数)\s*$', text[:target.start()])
                or _DATE_TOKENS.match(target[2].strip())
                or re.fullmatch(r'[一二两三四五六七八九十\d]+\s*(?:天|日|晚)(?:游|行程)?', target[2].strip())):
            return {}
    value = _clean_place(replacement[1] if replacement else target[1] or target[2])
    if not value:
        return {}
    if re.fullmatch(r'(?:一个|某个|其他|别的|另一个)?(?:别的|其他|另一)?(?:城市|地方|目的地)', value):
        return {}
    city, code = normalize_city(value)
    days = None
    if not city:
        suffix = re.fullmatch(r'(.+?)([一二两三四五六七八九十\d]{1,3})(?:日游|天游|天行程)', value)
        if not suffix:
            return {'city': None, 'destination': value, 'city_adcode': None}
        from .request import _days
        city, code = normalize_city(suffix[1])
        days = _days(value)
        if type(days) is not int or not 1 <= days <= 90:
            return {}
        if not city:
            value = suffix[1]
    return {'city': city, 'destination': city or value, 'city_adcode': code, **({'days': days} if days is not None else {})}


def extract_patch(text, request):
    """Explicit fields only. A destination-only edit cannot invent an origin.

    提问不是答案:「南京明天天气怎么样」里的「明天」不是出发日期,
    「我从哪走比较好呢」不是出发地。这里是第一道闸(第二道在 agent/slots.py)。
    """
    text = str(text or '').strip()
    if noncommittal(text):
        return {}
    from agent.slots import is_question
    if is_question(text):
        return {}
    patch = {}
    parsed = parse_travel_request(text)
    if request.get('kind') == 'itinerary':
        from .intake import parse_date
        departure = parse_date(text)
        if departure:
            patch['trip_date'] = departure
        if re.search(r'(?:只|仅).{0,10}(?:景区内|当地游玩)|不(?:含|包含|包括|算).{0,6}(?:往返|来回|交通)', text):
            patch['trip_scope'] = 'onsite'
        elif re.search(r'(?:包含|包括|算上|加上|含).{0,6}(?:往返|来回)|当天往返', text):
            patch['trip_scope'] = 'round_trip'
    for pattern in (r'(?:从)\s*([^，,。；;！？!?\n]{1,60}?)(?:出发|启程)',
                    r'(?:起点|出发地|出发点)(?:改为|改成|改到|换到|换成|是|为|设为|[：:])\s*([^，,。；;！？!?\n]{1,60})'):
        match = re.search(pattern, text)
        if match:
            value = _clean_place(match[1])
            if value and len(value) <= 60:
                patch.update(origin=value, origin_kind=_origin_kind(value))
            break
    if parsed.origin and parsed.destination:
        patch.update(origin=parsed.origin, origin_kind=parsed.origin_kind, destination=parsed.destination)
    target = re.search(r'(?:目的地|终点)(?:改为|改成|换成|是|为|设为|[：:])\s*([^，,。；;！？!?\n]{1,60})|'
                       r'(?:改去|改到|换到)\s*([^，,。；;！？!?\n]{1,60})', text)
    day_edit = re.search(r'第[一二两三四五六七八九十\d]+(?:天|日)|最后一天|首日|次日', text)
    # Rejecting the old city does not negate an affirmative replacement clause.
    # Only exact known cities may replace the whole itinerary; no substring guess.
    replacement = re.search(r'不(?:打算|准备|想|要|再)?去[^，,。；;！？!?\n]{2,16}?了\s*[，,。；;]?\s*'
                            r'(?:我|我们)?(?:打算去|准备去|想去|要去|改去|改到|换到)\s*'
                            r'([^，,。；;！？!?\n]{2,24})', text)
    tentative = re.search(r'可能|也许|考虑|可以吗|怎么样|是否|能不能|[?？]', text)
    if not day_edit and not tentative and (replacement or target and not re.search(r'不|别|取消', text[:target.start()])):
        value = _clean_place(replacement[1] if replacement else target[1] or target[2])
        if value:
            if request.get('kind') == 'itinerary':
                patch.update(_itinerary_city_patch(text))
            else:
                patch['destination'] = value
    if request.get('kind') == 'route' and not parsed.origin and parsed.destination:
        patch['destination'] = parsed.destination
    if re.search(r'(?:住宿|酒店|住哪|住的地方).{0,10}(?:你推荐|你来推荐|帮我推荐|推荐一下|由你推荐|你安排|你定)|'
                 r'(?:你|帮我).{0,5}推荐.{0,5}(?:住宿|酒店)', text):
        patch['accommodation_request'] = 'recommend'
    mode = _preferred_mode(text)
    if mode != 'all':
        patch['mode'] = mode
    elif re.search(r'(?:不限|所有|全部|各种)(?:交通)?方式|比较.*(?:方式|交通)|对比.*(?:方式|交通)', text):
        patch['mode'] = 'all'
    else:
        matches = re.findall(r'(?:改(?:成|为)?|换(?:成)?|优先|想|要)(?:乘坐|乘|坐)?(公共交通|公交|地铁|步行|走路|骑行|骑车|自驾|开车)', text)
        if len({_MODE[m] for m in matches}) == 1 and not re.search(r'不|别|拒绝', text):
            patch['mode'] = _MODE[matches[0]]
    return patch


def request_state_for_task(task):
    """Read new slots, or conservatively upgrade this envelope's own legacy data."""
    stored = task.get('request_state')
    if isinstance(stored, dict) and stored.get('schema_version') == 1:
        request = deepcopy(stored)
    else:
        request = parse_travel_request(task.get('goal', '')).as_dict()
        request.update(schema_version=1, accommodation_request=None, sources={})
        model = task.get('itinerary')
        if isinstance(model, dict):
            model_origin = model.get('origin')
            request.update(kind='itinerary', origin=model_origin or request.get('origin'),
                           origin_kind=(model.get('origin_kind', 'missing') if model_origin else request.get('origin_kind', 'missing')),
                           city=model.get('base_city'),
                           destination=model.get('destination_place') or request.get('destination') or model.get('base_city'), days=model.get('duration_days'))
        for update in task.get('updates') or []:
            request.update(extract_patch(update, request))
    city, code = normalize_city(request.get('city'))
    request.update(city=city, city_adcode=code)
    if request.get('kind') == 'itinerary':
        # Read-repair only this envelope's own explicitly stored goal/updates.
        if not request.get('destination'):
            request['destination'] = parse_travel_request(task.get('goal', '')).destination or city
            for update in task.get('updates') or []:
                request.update(extract_patch(update, request))
        model = task.get('itinerary') or {}
        if (model.get('destination_place') == request.get('destination')
                and model.get('scenic_destination', {}).get('status') == 'verified'):
            request['city'] = model.get('base_city') or request.get('city')
    return request


def merge_request_state(task, text, *, continuing):
    request = request_state_for_task(task)
    patch = extract_patch(text, request)
    request.update(patch)
    request.setdefault('sources', {})
    for key in patch:
        request['sources'][key] = {'source': 'user_update' if continuing else 'user_request', 'status': 'provided'}
    # A day patch already changed the authoritative itinerary before this call.
    model = task.get('itinerary')
    if isinstance(model, dict):
        model.pop('reuse_partial_days', None)
        if (not model.get('origin') and request.get('origin') and
                (not continuing or request.get('origin_kind') in ('place', 'current', 'home'))):
            model['origin'] = request['origin']
            model['origin_kind'] = request.get('origin_kind', 'place')
            model.setdefault('evidence', {})['origin'] = 'user_request'
        if continuing and patch and set(patch) <= {'origin', 'origin_kind', 'accommodation_request'}:
            model['reuse_partial_days'] = list(range(1, (model.get('duration_days') or 0) + 1))
        normalized_base, _ = normalize_city(model.get('base_city'))
        if normalized_base:
            model['base_city'] = normalized_base
        if 'origin' in patch:
            model.update(origin=request['origin'], origin_kind=request['origin_kind'])
            model.setdefault('evidence', {})['origin'] = 'user_update' if continuing else 'user_request'
        if 'city' in patch or 'destination' in patch:
            previous_city, _ = normalize_city(model.get('base_city'))
            destination_changed = request.get('destination') != model.get('destination_place', previous_city)
            duration_changed = 'days' in patch and patch['days'] != model.get('duration_days')
            if duration_changed:
                model['duration_days'] = patch['days']
                model.setdefault('evidence', {})['duration_days'] = 'user_update' if continuing else 'user_request'
            if previous_city != request['city'] or duration_changed or destination_changed:
                # All day-specific proposals and road evidence belong to the old
                # city. Keep duration/origin, invalidate every derived artifact.
                model.update(day_stops={}, day_suggestions={},
                             confirmed_places={},
                             invalidated_days=list(range(1, (model.get('duration_days') or 1) + 1)))
                model.pop('journey', None)
                model.pop('proposal', None)
                model.pop('proposal_error', None)
                model.pop('proposal_legacy_days', None)
                model.pop('reuse_partial_days', None)
                model.pop('scenic_destination', None)
                model.pop('selected_hotel', None)
                model['patches'] = []
                model.setdefault('evidence', {})['base_city'] = 'user_update'
            model['base_city'] = request['city']
        model['destination_place'] = request.get('destination') or model.get('destination_place') or model.get('base_city')
        if 'mode' in patch:
            model.setdefault('route_preferences', {})['mode'] = request['mode']
        if 'trip_scope' in patch:
            model['trip_scope'] = request['trip_scope']
        if 'trip_date' in patch:
            model['trip_date'] = request['trip_date']
        if 'accommodation_request' in patch:
            model['accommodation_request'] = request['accommodation_request']
        model_origin = model.get('origin')
        request.update(kind='itinerary', origin=model_origin or request.get('origin'),
                       origin_kind=(model.get('origin_kind', 'missing') if model_origin else request.get('origin_kind', 'missing')),
                       city=model.get('base_city'), destination=model.get('destination_place') or model.get('base_city'), days=model.get('duration_days'))
    city, code = normalize_city(request.get('city'))
    request.update(city=city, city_adcode=code)
    if request.get('kind') == 'itinerary':
        request['destination'] = request.get('destination') or city
    for key in ('origin', 'destination', 'city', 'days', 'mode', 'accommodation_request'):
        request['sources'].setdefault(key, {'source': 'user_request' if request.get(key) is not None else 'missing',
                                          'status': 'provided' if request.get(key) is not None else 'unknown'})
    request['missing_fields'] = ([key for key in ('origin', 'destination') if not request.get(key)]
                                 if request.get('kind') == 'route' else ['destination'] if not request.get('destination') else [])
    task['request_state'] = request
    return task


_MODE_EXCLUSION = re.compile(
    r'(?:今天|这次|这趟|现在|目前|下雨|太热|太冷|风大|太累|赶时间)?'
    r'(?:我|我们)?(?:不想|不要|别|不考虑|排除|去掉|不打算|没法|不能)(?:推荐|选|用|走|坐|乘|骑|开)?'
    r'(?:骑行|骑车|共享单车|单车|自行车|步行|走路|公交|地铁|公共交通|自驾|开车|打车|网约车)'
)


def has_mode_exclusion(text) -> bool:
    text = str(text or '').strip()
    if not text or noncommittal(text):
        return False
    from agent.slots import is_question
    if is_question(text):
        return False
    return bool(_MODE_EXCLUSION.search(text))


def continuation_demand(state, text):
    """Recognize business slot replies before a probabilistic intent classifier."""
    from agent.routing.demand import Demand
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    if (state.get('active_domain') != 'travel' or task.get('status') != 'active'
            or noncommittal(text) or explicit_new(text)):
        return None
    request = request_state_for_task(task)
    if request.get('kind') not in KINDS:
        return None
    patch = extract_patch(text, request)
    mode_excluded = has_mode_exclusion(text)
    followup = re.search(r'(?:绿色|低碳|环保|省碳).{0,12}(?:方案|计划|安排|推荐)|(?:方案|计划).{0,8}(?:更绿色|更低碳|更环保)|重新规划', text)
    if patch or mode_excluded or followup:
        rule = 'travel_mode_constraint' if (mode_excluded and not patch) else 'travel_state_update'
        return Demand(domain='travel', act='update', relation='continue', intent='travel_planning',
                      message=text, evidence=text[:300], rule=rule)
    return None


def recover_legacy_task(state, *, user_id, conversation_id):
    """Repair only an owned, uninterrupted legacy slot-reply overwrite."""
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    decision = state.get('last_decision') or {}
    current_request = parse_travel_request(task.get('goal', ''))
    if (state.get('active_domain') != 'travel' or task.get('status') != 'active'
            or task.get('user_id') != str(user_id) or task.get('conversation_id') != str(conversation_id)
            or decision.get('domain') != 'travel' or decision.get('relation') != 'continue'
            or task.get('request_state') or task.get('itinerary')
            or current_request.kind == 'route' and current_request.origin and current_request.destination
            or current_request.kind == 'itinerary' and current_request.city and current_request.days):
        return state
    goal = task.get('goal', '')
    def slot_reply(text):
        return bool(not noncommittal(text) and (extract_patch(text, {'kind': 'itinerary'}) or
                    re.search(r'(?:绿色|低碳|环保|省碳).{0,12}(?:方案|计划|安排|推荐)', text)))
    if not slot_reply(goal):
        return state
    recent = state.get('recent') or []
    additions = []
    for index in range(len(recent) - 1, -1, -1):
        item = recent[index]
        if item.get('role') != 'user':
            continue
        text = str(item.get('content', ''))
        request = parse_travel_request(text)
        if request.kind == 'route' and request.origin and request.destination and 'accommodation_request' in extract_patch(goal, {'kind': 'itinerary'}):
            return state
        if (request.kind == 'itinerary' and request.city and request.days or
                request.kind == 'route' and request.origin and request.destination):
            from .itinerary import seed_itinerary, save_day_suggestions
            repaired = deepcopy(task)
            repaired.update(goal=text, updates=list(reversed(additions)),
                            version=task.get('version', 1) + 1, restored_from_session_history=True)
            model = seed_itinerary(text)
            if model:
                for entry in recent[index + 1:]:
                    if entry.get('role') == 'assistant':
                        save_day_suggestions(model, entry.get('content', '').split('**地图与低碳交通**')[0])
                        break
                repaired.update(itinerary=model, task_kind='itinerary')
            merge_request_state(repaired, goal, continuing=True)
            state['task_envelopes']['travel'] = repaired
            state.setdefault('last_requests', {})['travel'] = text
            return state
        if not slot_reply(text):
            return state
        additions.append(text)
    return state


def tool_context_for_task(state, *, user_id, conversation_id):
    """Trusted current-task projection; callers reload state before tool execution."""
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    if (not user_id or not conversation_id or state.get('active_domain') != 'travel'
            or task.get('status') != 'active' or task.get('user_id') != str(user_id)
            or task.get('conversation_id') != str(conversation_id)
            or not isinstance(task.get('task_id'), str) or not task['task_id']
            or type(task.get('version')) is not int or task['version'] < 1):
        return None
    request = request_state_for_task(task)
    if (request.get('kind') not in KINDS or request.get('mode', 'all') not in MODES
            or request.get('origin_kind', 'missing') not in ORIGIN_KINDS
            or any(request.get(key) is not None and (not isinstance(request[key], str) or not request[key] or len(request[key]) > 120)
                   for key in ('origin', 'destination', 'city'))
            or request.get('days') is not None and (type(request['days']) is not int or not 1 <= request['days'] <= 90)):
        return None
    return {**{key: request.get(key) for key in ('kind', 'origin', 'origin_kind', 'destination', 'city', 'days', 'mode',
                                               'city_adcode', 'accommodation_request', 'trip_date', 'trip_scope',
                                               'missing_fields')},
            'schema_version': 1, 'status': 'active', 'user_id': str(user_id),
            'conversation_id': str(conversation_id), 'task_id': task['task_id'], 'version': task['version']}


def classifier_projection(state):
    """Bounded task slots, not identities, keys, raw goals or assistant proposals."""
    task = (state.get('task_envelopes') or {}).get('travel') or {}
    if state.get('active_domain') != 'travel' or task.get('status') != 'active':
        return None
    request = request_state_for_task(task)
    return {key: (value[:80] if isinstance(value, str) else value)
            for key in ('kind', 'origin', 'origin_kind', 'destination', 'city', 'days', 'mode', 'accommodation_request',
                        'trip_date', 'trip_scope')
            if (value := request.get(key)) is not None and isinstance(value, (str, int))}


def bound_route_arguments(task, *, user_id, conversation_id, task_id=None, task_version=None):
    """Validate the host-owned task before supplying mandatory business slots."""
    if (not isinstance(task, dict) or type(task.get('schema_version')) is not int or task.get('schema_version') != 1
            or task.get('status') != 'active' or not user_id or not conversation_id
            or task.get('user_id') != str(user_id) or task.get('conversation_id') != str(conversation_id)
            or not isinstance(task.get('task_id'), str) or not task['task_id']
            or type(task.get('version')) is not int or task['version'] < 1
            or task_id is not None and task['task_id'] != task_id
            or task_version is not None and task['version'] != task_version):
        raise ValueError('当前旅行任务归属或版本不一致，未执行路线查询')
    if task.get('kind') != 'route':
        raise ValueError('当前是多日行程，请使用行程规划；未将目的城市冒充具体路线终点')
    from .request import route_with_default_origin
    effective = route_with_default_origin(TravelRequest(kind='route', origin=task.get('origin'),
        origin_kind=task.get('origin_kind', 'missing'), destination=task.get('destination'),
        city=task.get('city'), mode=task.get('mode', 'all'))).as_dict()
    missing = [key for key in ('origin', 'destination') if not effective.get(key)]
    if missing:
        raise ValueError('当前路线仍缺少：' + '、'.join(missing))
    if task.get('origin_kind') == 'home':
        raise ValueError('请提供本次愿意使用的家庭附近站点，不会用当前位置替代家的地址')
    if (task.get('mode', 'all') not in MODES or
            any(not isinstance(effective[key], str) or len(effective[key]) > 120 for key in ('origin', 'destination'))):
        raise ValueError('当前路线参数格式无效')
    return {key: effective.get(key) or ('' if key == 'city' else 'all')
            for key in ('origin', 'destination', 'city', 'mode')}
