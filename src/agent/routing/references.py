"""Resolve short follow-ups from the last visible, owned exchange.

This module never executes an action. A resolved public concept can enter
knowledge search. A trip answer is a local view of the current version.
Neither model output nor arbitrary past text is used as a replacement query.
"""
from dataclasses import dataclass, field
import math
import re

# Public concepts only. Unrecognized or competing objects require clarification.
_SUBJECT = re.compile(
    r'变频空调|中央空调|空调|电冰箱|冰箱|洗衣机|烘干机|洗碗机|电风扇|空气源热泵|热泵|'
    r'燃气热水器|电热水器|热水器|节水花洒|花洒|电饭煲|电磁炉|电视机|照明|光伏|'
    r'峰谷电价|阶梯电价|碳积分|碳普惠|新能源汽车|电动汽车|燃油车|私家车|共享单车|'
    r'高铁|地铁|公交车?|骑行|步行')
_TOPIC = re.compile(
    r'(?:那|那么|请问)?(它|这个|那个|前者|后者|这种方式|这种设备|这个设备|这个电器|这项政策)'
    r'((?:的)?(?:怎么|如何|为什么|能不能|可以|是否|有什么|有哪些|有多|会不会|真的|是不是|大概|需要|适合|'
    r'耗电|用电|节能|省电|节电|省水|节水|费电|碳排|优点|缺点|好处|原理|寿命|能耗|工作原理|费用|功率|'
    r'效率|价格|成本|优缺点|区别|一天|一年|一个月|每月|每天|每年|会|能省|还|值不值得)'
    r'[\u4e00-\u9fff0-9.%℃]{0,40})')
_NUM = r'[一二两三四五六七八九十\d]{1,3}'
_DAY = re.compile(r'第(' + _NUM + r')天')
_POINTER = r'(?:它|那里|那儿|此处|这个|那个|这个景点|那个景点|这个地方|那个地方|这个地点|这条路线|这个方案|这站|这一站)'
_ASK = re.compile(r'(?:那|那么|请问|帮我看看)?(' + _POINTER + r')(?:的)?'
                  r'(在哪儿?|在哪里|在什么地方|地址(?:是什么|在哪儿?)?|位置(?:在哪儿?|是什么)?|'
                  r'叫什么(?:名字)?|是哪个(?:景点|地方)?|是什么|是哪里|'
                  r'(?:建议|大概|预计)?(?:要|需要|能|建议)?(?:玩|逛|停留|游玩|游览|待|用时|花)?(?:多长时间|多久|几分钟|几个小时)|'
                  r'要?多少钱|费用(?:是多少)?|多远|距离(?:是多少)?|碳排(?:放)?(?:是多少|多少)?)(?:呢|啊|呀)?')
_EDIT = re.compile(
    r'(?:那|请|我想|麻烦)?(?:帮我)?(?:(?:就)?(?:选|选择|删除|删掉|取消|去掉|换掉|确认|预订|改掉|去|改成|换成)'
    + _POINTER + r'|(?:把|将)?' + _POINTER +
    r'(?:删掉|删除|取消|去掉|换掉|改掉|改为|换成|改成|移到|放到|换到|不要了)[^，。!?！？]{0,35})(?:吧)?')
_DIRECT = re.compile(r'(?:请问|那|我想知道)?(?:第(?P<day>' + _NUM + r')天的?)?第(?P<stop>'
                     + _NUM + r')(?:个景点|个地点|个|站)(?:的)?(?P<what>.*?)(?:呢)?')
_NAMED = re.compile(r'(?:请问)?(?P<name>[\w·（）() -]{2,40}?)的?(?:在哪里|在哪儿|在哪|地址是什么|位置在哪|'
                    r'建议停留多久|建议玩多久|要玩多久|玩多久|门票多少钱|停留多久)')
_RELATIVE_DAY = re.compile(r'^(?:那天|这一天|当天|那一天)')
_CORRECTION = re.compile(r'(?:(?:我说的是|我指的是|指的是|是指)|不是(?P<old>' + _SUBJECT.pattern
                         + r')[，,]?是)(?P<new>' + _SUBJECT.pattern + r')')
_WHOLE = ('整个行程','全部行程','整趟行程','这次行程','全程')
_ANSWERS = {'前者':1, '后者':2, '第一个':1, '第二个':2, '第三个':3, '第四个':4, '1':1, '2':2, '3':3, '4':4}
_FIELDS = ('name','location','duration','cost','distance','carbon')


@dataclass(frozen=True)
class Resolution:
    kind: str
    answer: str = ''
    query: str = ''
    waiting: bool = False
    focus: dict = field(default_factory=dict)


def _clean(text):
    return re.sub(r'\s+', '', text or '').rstrip('。！？?!')


def _topics(text):
    return list(dict.fromkeys(_SUBJECT.findall(text or '')))


def _latest_focus(pairs):
    """Only an uninterrupted visible chain can carry a prior public topic."""
    if not pairs:
        return {}
    meta = pairs[0][1].get('metadata')
    focus = meta.get('reference_focus') if isinstance(meta, dict) else None
    if not isinstance(focus, dict):
        return {}
    if focus.get('kind') not in ('topic','topic_question'):
        return focus
    for user, answer in pairs:
        topics = _topics(user['content'])
        if topics and (focus.get('kind') == 'topic_question' or focus.get('subject') in topics):
            return focus
        older = answer.get('metadata')
        anchor = older.get('reference_focus') if isinstance(older, dict) else None
        if not isinstance(anchor, dict) or anchor.get('kind') not in ('topic','topic_question'):
            break
    # A named correction can still answer a question with no prior candidates.
    if focus.get('kind') == 'topic_question' and not _topics(pairs[0][1]['content']):
        return focus
    return {}


def _topic_reply(text, previous, assistant, focus):
    pending = focus.get('kind') == 'topic_question'
    correction = _CORRECTION.fullmatch(text)
    if correction and focus.get('kind') not in ('topic_question','topic'):
        return None
    question = _clean(previous) if pending or correction else text
    match = _TOPIC.fullmatch(question)
    if not match or re.search(r'授权|保存|记住|忘记|发给|替我|改成|换成|帮我|我的|[他她你]|取消|删除|打开|确认|第.天|怎么去|怎么走', match[2]):
        return None
    if correction:
        label = correction['new']
        if correction['old'] and (focus.get('kind') != 'topic' or focus.get('subject') != correction['old']):
            return None
    elif pending:
        labels = _topics(assistant)
        number = _ANSWERS.get(text)
        if number and number <= len(labels) and (text != '后者' or len(labels) == 2):
            label = labels[number-1]
        elif _SUBJECT.fullmatch(text):
            label = text
        elif number:
            return Resolution('clarify', '这个序号没有明确对应的选项。请直接说明对象和问题。', waiting=True)
        else:
            return None
    else:
        names = []
        labels = _topics(previous)
        if focus.get('kind') == 'topic' and _SUBJECT.fullmatch(str(focus.get('subject', ''))):
            labels = [focus['subject']]
        if re.search(r'取消|先不|不聊|不说|不考虑|不想|不要|没有|别再|忘记|假设|如果|[两二三四五2-9多几]台|[“”「」"]', previous):
            labels = []
        if labels:
            # Assistant text can signal ambiguity, never supply a sole antecedent.
            names = _topics(assistant)
            if names and not set(names).intersection(labels):
                labels = []
            elif names:
                labels = list(dict.fromkeys(labels + names))
        if (len(labels) == 2 and match[1] in ('前者', '后者') and labels == _topics(previous)
                and (len(names) < 2 or names == labels)):
            label = labels[int(match[1] == '后者')]
        elif len(labels) == 1 and match[1] not in ('前者', '后者'):
            label = labels[0]
        else:
            listed = '、'.join(f'{i}. {value}' for i, value in enumerate(labels[:4], 1))
            prompt = (f'你指的是哪一个？{listed}。回复名称或序号就能接着问。'
                      if listed else '你说的“它”具体指什么？请告诉我名称，我再接着回答。')
            return Resolution('clarify', prompt, waiting=True, focus={'kind':'topic_question'})
    return Resolution('topic', query=label + match[2] + '？', focus={'kind':'topic', 'subject':label})


def _ask_stop(field, task=None):
    prompt = '你指的是哪一站？请说具体的天数和站次，比如“第1天第2站”。'
    if field == 'duration' and task:
        prompt = '你问的是整段行程、某一天，还是某一站的用时？可以回复“整个行程”“第2天”或“第1天第2站”。'
    focus = ({'kind':'stop_question', 'field':field, 'task_id':task['task_id'], 'version':task['version']}
             if task else {})
    return Resolution('clarify', prompt, waiting=True, focus=focus)


def _field(question):
    if re.search('分钟|小时|多久|多长时间', question):
        return 'duration'
    if re.search('地址|位置|在哪|在什么', question):
        return 'location'
    if re.search('多少钱|费用', question):
        return 'cost'
    if re.search('多远|距离', question):
        return 'distance'
    if '碳排' in question:
        return 'carbon'
    return 'name'


def _route_answer(tool, field):
    from agent.travel.plan_check import check_plan
    choice = tool.get('confirmed_choice_id')
    if tool.get('travel_stage') != 'confirmed' or not choice:
        return None
    selected = [r for r in tool.get('routes') or [] if isinstance(r, dict) and r.get('choice_id') == choice]
    if len(selected) != 1 or (tool.get('recommended') or {}).get('choice_id') != choice:
        return None
    check = check_plan(tool)
    if check.recommended_index not in check.eligible_indexes or check.problems not in (
            (), ('recommendation_not_highest_scored',)):
        return None
    route = selected[0]
    mode = route.get('type')
    if mode != tool.get('confirmed_route') or not isinstance(mode, str) or not re.fullmatch(
            r'[\u4e00-\u9fff（）()·+ /]{1,22}', mode):
        return None
    metric = {'duration':('duration_min','分钟','用时'), 'distance':('distance_km','公里','距离'),
              'cost':('cost_yuan','元','费用'), 'carbon':('carbon_kg','千克','碳排放')}.get(field)
    if not metric:
        return None
    value = route.get(metric[0])
    known = type(value) in (int, float) and 0 <= value < 10**12 and math.isfinite(value)
    detail = (f'已有估算为 {value} {metric[1]}' if known else '没有可核对的数值')
    return Resolution('route', f'上轮已确认的{mode}路线，{metric[2]}{detail}。这是当时的记录，未实时重查。', focus={'kind':'route'})


def _public_stop(task, rows, day, slot, field):
    from agent.travel.observations import public_point
    from agent.travel.journey import _match_key
    from agent.travel.proposal import parse_proposal, ProposalError

    row = next((item for item in rows if item['day'] == day), {})
    point = next((p for p in row.get('places') or [] if p.get('place_index') == slot), {})
    model = task['itinerary']
    saved = ((model.get('confirmed_places') or {}).get(str(day)) or {}).get(str(slot)) or {}
    if (not point or point.get('selection_status') != 'user_confirmed'
            or point.get('provenance') != 'user_confirmation'
            or saved.get('provenance') != 'user_confirmation' or type(saved.get('place_index')) is not int
            or saved['place_index'] != slot or public_point(point) != public_point(saved)
            or not re.fullmatch(r'[\w·（）() -]{2,40}', point['name'])
            or re.search(r'小区|号楼|住址|住所|家庭地址|家里|室$', point['name'])):
        return None
    city, name = point['city'], point['name']
    answer = f'第{day}天第{slot}站是{city}的「{name}」。'
    if field == 'location':
        address = point.get('address')
        if (isinstance(address, str) and address == saved.get('address')
                and re.fullmatch(r'[\w·（）() -]{3,70}', address)
                and not re.search(r'\d{7}|小区|号楼|住址|宿舍|住宅|单元|室$', address)):
            answer += f'已确认地点的地图地址是{address}。'
        else:
            answer += '没有可核对的详细地址，请以地图中的已选地点为准。'
    elif field == 'duration':
        minutes = None
        try:
            if model.get('proposal') and not (model.get('proposal_error') or model.get('proposal_legacy_days')):
                days = parse_proposal(model['proposal'], model)['days']
                record = next(entry for entry in days if entry['day'] == day)
                stop = record['stops'][slot - 1]
                if (_match_key(stop['name'], city) == _match_key(name, city)
                        and row.get('requested_places') == [s['name'] for s in record['stops']]):
                    minutes = stop.get('stay_minutes')
        except (ProposalError, StopIteration, IndexError, ValueError, KeyError, TypeError):
            pass
        answer += (f'行程里建议停留 {minutes} 分钟，不含路上和排队时间。'
                   if type(minutes) is int and minutes >= 0 else
                   '没有与这个地点匹配的停留时长记录，暂时无法估算游玩时间。')
    elif field == 'cost':
        answer += '这份行程没有核验该景点的票价。'
    elif field in ('distance', 'carbon'):
        answer += '请指定出发站和到达站，才好区分要查的交通路段。'
    return Resolution('stop', answer, focus={'kind':'stop', 'task_id':task['task_id'],
                                            'version':task['version'], 'day':day, 'slot':slot})


def _matches_task(focus, task):
    return (bool(task) and focus.get('task_id') == task.get('task_id')
            and type(focus.get('version')) is int and focus['version'] == task.get('version'))


def _review(state, uid, cid, question):
    from agent.travel.itinerary import confirmed_trip_review
    focus = {}
    answer = confirmed_trip_review(None, question, user_id=uid, conversation_id=cid, state=state, focus_out=focus)
    if answer:
        return Resolution('day', answer, focus=focus)
    return None


def _trip_reply(state, uid, cid, focus, direct, field, text, *, pointer, named):
    from agent.travel.itinerary import _owned_task, _current_journey, _progress_days
    from agent.travel.request import _days
    task = _owned_task(state, uid, cid)
    rows = _progress_days(_current_journey(task))
    if not rows or state.get('expected_slot') or state.get('travel_intake'):
        return None
    bound = _matches_task(focus, task) and focus.get('kind') in ('day','stop','stop_question')
    day = focus.get('day') if bound else None
    if type(day) is not int or day not in {row['day'] for row in rows}:
        day = None
    slot = focus.get('slot') if day and focus.get('kind') == 'stop' else None
    pending = bound and focus.get('kind') == 'stop_question'
    if pending and focus.get('field') == 'duration' and (_DAY.fullmatch(text) or text in _WHOLE):
        question = (text if _DAY.fullmatch(text) else '这次行程') + '要多久'
        return _review(state, uid, cid, question) or Resolution(
            'clarify', '当前行程还没有完整的时间记录。请先核对天数和待选站点。', waiting=True)
    if direct:
        if direct['day']:
            day = _days(direct['day'] + '天')
        elif len(rows) == 1:
            day = rows[0]['day']
        if not day:
            return _ask_stop(field, task)
        slot = _days(direct['stop'] + '天')
        if pending and not direct['what'] and focus.get('field') in _FIELDS:
            field = focus['field']
    elif _RELATIVE_DAY.match(text):
        if day:
            question = _RELATIVE_DAY.sub(f'第{day}天', text, count=1)
            return _review(state, uid, cid, question)
        return None
    elif named and not pointer:
        matches = [(row['day'], p['place_index']) for row in rows for p in row.get('places') or []
                   if named['name'] == p.get('name') and p.get('selection_status') == 'user_confirmed']
        if not matches:
            return None
        if len(matches) != 1:
            return _ask_stop(field, task)
        day, slot = matches[0]
    elif pointer:
        if not day or pointer[1] in ('这条路线','这个方案'):
            return _ask_stop(field, task)
        if not slot and focus.get('kind') == 'day':
            places = next(r for r in rows if r['day'] == day).get('places') or []
            if len(places) == 1:
                slot = places[0]['place_index']
            elif len(places) > 1:
                return Resolution('clarify', f'第{day}天有 {len(places)} 个已选地点。你问哪一站？可以回复“第2站”。',
                                  waiting=True, focus={'task_id':task['task_id'], 'version':task['version'],
                                                       'day':day, 'kind':'stop_question', 'field':field})
    else:
        return None
    if type(slot) is not int or slot < 1:
        return None
    return _public_stop(task, rows, day, slot, field)


def _exchange(memory, user_id, conversation_id, visible):
    reader = getattr(memory, 'get_archived_history', None)
    if not callable(reader) or not user_id or not conversation_id:
        return []
    try:
        history = reader(conversation_id, user_id=user_id)
    except (LookupError, OSError, RuntimeError):
        return []
    # A withdrawal must break the chain, never silently fall back to older turns.
    tail = history[-12:] if isinstance(history, list) else []
    safe = visible(user_id, tail)
    if not isinstance(safe, list):
        return []
    valid = []
    for end in range(len(tail), 1, -2):
        pair = tail[end-2:end]
        if (not all(isinstance(m, dict) and isinstance(m.get('content'), str) for m in pair)
                or [m.get('role') for m in pair] != ['user', 'assistant']
                or len(safe) < 2 or safe[-2:] != pair):
            break
        valid.append(pair)
        safe = safe[:-2]
    return valid


def _last_route(pairs, field):
    for _, candidate in pairs:
        data = candidate.get('metadata') or {}
        if (data.get('reference_focus') or {}).get('kind') == 'route':
            continue
        snapshot = data.get('presentation') or {}
        tool = snapshot.get('tool_result') or {}
        if (type(snapshot.get('schema_version')) is not int or snapshot.get('schema_version') != 1
                or snapshot.get('presentation_status') or tool.get('request_kind') != 'route'):
            break
        return _route_answer(tool, field) or Resolution(
            'clarify', '还不能唯一核对你说的路线，请用最新路线卡指明具体方案。', waiting=True)
    return None


def resolve(state, text, memory, *, user_id, conversation_id, visible):
    """Return a local answer, a public search query, a clarification, or no match."""
    if not isinstance(text, str) or len(text) > 90:
        return None
    text = _clean(text)
    if text in ('它', '它呢', '那它呢', '那它', '它们呢'):
        return Resolution('clarify', '你说的是哪个对象，想了解它的哪一方面？当前任务不会因此改变。', waiting=True)
    if _EDIT.fullmatch(text):
        if not re.search(r'它|那个|那里|这个|这条路线|这个方案', text):
            return None  # explicit current-stop edits have an existing, versioned path
        return Resolution('clarify', '你想操作哪个对象？请说明具体的方案、天数和站次，或用最新卡片上的按钮确认。当前任务未改动。', waiting=True)
    pointer, direct = _ASK.fullmatch(text), _DIRECT.fullmatch(text)
    if direct and direct['what'] and not _ASK.fullmatch('它' + direct['what']):
        return None  # leave explicit edits, date answers and compound goals alone
    named = _NAMED.fullmatch(text) if state.get('active_domain') == 'travel' else None
    relative = _RELATIVE_DAY.match(text)
    topic = _TOPIC.fullmatch(text)
    choice = text in _ANSWERS or _SUBJECT.fullmatch(text) or _CORRECTION.fullmatch(text)
    if not (pointer or direct or relative or named or topic or choice or text in _WHOLE or _DAY.fullmatch(text)):
        return None
    pairs = _exchange(memory, user_id, conversation_id, visible)
    previous, assistant = pairs[0] if pairs else ({}, {})
    focus = _latest_focus(pairs)
    if topic or choice:
        if not pointer or focus.get('kind') in ('topic','topic_question'):
            reply = _topic_reply(text, previous.get('content', ''), assistant.get('content', ''), focus)
            if reply:
                return reply
    if direct and not direct['day'] and not direct['what'] and focus.get('kind') not in ('stop_question','day','stop'):
        return None
    field = _field(text)
    try:
        if pointer and pointer[1] in ('它','这个','那个','这条路线','这个方案'):
            route = _last_route(pairs, field)
            if route:
                return route
        reply = _trip_reply(state, user_id, conversation_id, focus, direct, field, text,
                            pointer=pointer, named=named)
        if reply:
            return reply
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError):
        pass  # A malformed historical record cannot authorize a guess.
    if direct and (direct['day'] or focus.get('kind') in ('day','stop','stop_question')):
        return Resolution('clarify', '当前行程里没能核对到这个已确认站点。请查看最新的行程卡，再告诉我第几天、第几站。', waiting=True)
    if pointer and state.get('active_domain') == 'travel':
        return _ask_stop(field)
    if pointer:
        return (_topic_reply(text, previous.get('content',''), assistant.get('content',''), focus)
                or Resolution('clarify', '你说的“它”指哪个对象？请补充具体名称或行程中的天数和站次。', waiting=True))
    return None

