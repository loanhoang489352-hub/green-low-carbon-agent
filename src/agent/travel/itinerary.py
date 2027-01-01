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


def _current_journey(task):
    """Progress and gap edits require the exact active version, not just a similar goal."""
    model = task.get('itinerary') if task else None
    journey = model.get('journey') if isinstance(model, dict) else None
    if (not isinstance(journey, dict) or not task.get('task_id')
            or type(task.get('version')) is not int or task['version'] < 1
            or type(journey.get('task_version')) is not int
            or journey['task_version'] != task['version'] or journey.get('task_id') != task['task_id']):
        return None
    return journey


def _progress_days(journey):
    """Incomplete legacy rows can be displayed only if their positions are unambiguous."""
    rows = journey.get('days') if isinstance(journey, dict) else None
    if not isinstance(rows, list):
        return []
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or type(row.get('day')) is not int or not 1 <= row['day'] <= 90
                or row['day'] in seen or any(not isinstance(row.get(k, []), list)
                    for k in ('requested_places', 'places', 'unresolved_places'))):
            return []
        seen.add(row['day'])
        positions = set()
        for point in row.get('places', []):
            index = point.get('place_index') if isinstance(point, dict) else None
            if type(index) is not int or index <= 0 or index in positions:
                return []
            positions.add(index)
    return sorted(rows, key=lambda row: row['day'])


def _empty_day(row):
    return not any(row.get(k) for k in ('places', 'requested_places', 'unresolved_places'))


def _verification_prompt(operation):
    """Keep a named stop visible even when no current map proof is selectable."""
    name = operation['target_name']
    day, index = operation['day'], operation['place_index']
    if not name:
        return f'请在“第{day}天第{index}站改为”后填写同城公共景点名称。'
    reason = {
        'unmatched': '地图暂未匹配到可核验的地点',
        'ambiguous': '暂时无法区分同名地点',
        'verified': '原候选已无法直接确认',
    }.get(operation['status'], '本次地点核验未完成')
    return (f'已保留「{name}」，{reason}。可回复“重新核验本站”，'
            f'或在“第{day}天第{index}站改为”后填写更具体的公共地标名称。')


def pending_stop_prompt(journey, pending, *, mode=None):
    """Guide the next choice without reprinting intercity directions or assuming consent."""
    from .journey import _safe_name
    rows = _progress_days(journey)
    number, slot = pending['day'], pending['place_index']
    day = next((d for d in rows if d['day'] == number), None)
    if not day:
        return '暂时无法核对当前站点，请重新查看行程后再选。'
    entry = next((p for p in (day.get('places') or []) + (day.get('unresolved_places') or [])
                  if isinstance(p, dict) and p.get('place_index') == slot), {})
    options = entry.get('candidate_alternatives') or (
        [entry] if entry.get('id') and entry.get('candidate_scope') != 'distinct_sites' else [])
    names = [name for item in options if isinstance(item, dict)
             if (name := _safe_name(item.get('name')))]
    previous = [p for row in rows for p in row.get('places', [])
                if (row['day'], p['place_index']) < (number, slot)
                and p.get('selection_status') == 'user_confirmed' and p.get('status') == 'verified']
    lines = []
    if previous:
        last = _safe_name(previous[-1].get('name'))
        if last:
            lines.append(f'已选「{last}」。')
    title = f'**第{number}天 · 第{slot}站** '
    from .operation import stop_operation
    operation = stop_operation(journey)
    if operation and operation['action'] != 'confirm_stop':
        detail = _verification_prompt(operation)
        if names and entry.get('candidate_scope') == 'address_check':
            detail += f'「{names[0]}」的地址证据需重新核验。'
        lines.append(title + detail)
    elif not names:
        lines.append(title + '请补充一个同城公共景点名称。')
    elif entry.get('candidate_scope') == 'address_check':
        lines.append(title + (f'找到「{names[0]}」，请核对卡片中的地址后确认。' if len(names) == 1 else
                              f'找到 {len(names)} 个匹配地点，请按地址选一处。'))
    elif len(names) == 1:
        lines.append(title + f'请确认是否去「{names[0]}」，也可以换一个地点。')
    else:
        lines.append(title + f'请从 {len(names)} 个候选中选一处。' + '、'.join(names[:3]) +
                     ('等，见下方卡片。' if len(names) > 3 else '。'))
    progress = journey.get('choice_progress') or {}
    if progress.get('remaining'):
        lines.append(f"已定 {progress['confirmed']}/{progress['total']} 站，剩余 {progress['remaining']} 站待处理。")
    if number == 1 and slot == 1:
        lines.append('选好景点后再确定住宿，最后一起比较交通、用时和碳排。'
                     if journey.get('hotel_choice_required') else '选好景点后，再一起比较交通、用时和碳排。')
    if mode in ('walking', 'cycling', 'transit'):
        label = {'walking': '步行', 'cycling': '骑行', 'transit': '公共交通'}[mode]
        lines.append(f'会按你选择的{label}核验相邻站点。')
    return '\n'.join(lines)


def itinerary_progress(journey):
    """Describe saved choices and the next blocker without selecting or confirming anything."""
    rows = _progress_days(journey)
    if not rows:
        return ''
    stage = journey.get('choice_stage')
    summaries, empty = [], []
    for row in rows:
        day = row['day']
        count = sum(1 for point in row.get('places', [])
                    if point.get('selection_status') == 'user_confirmed')
        if count:
            summaries.append(f'第{day}天已确认{count}个地点')
        elif _empty_day(row):
            empty.append(day)
    prefix = '，'.join(summaries[:5]) + '。' if summaries else ''
    if stage == 'missing':
        if empty:
            day = empty[0]
            return (prefix + f'第{day}天还没有安排地点。请回复“第{day}天去”加上具体景点名。'
                    '其他天已确认的地点会保留。')
        return prefix + '还有地点未能核验。请说明要补充的天数和具体地点。'
    if stage == 'hotel':
        return prefix + ('请在住宿候选中选择一家酒店。' if journey.get('hotels')
                         else '暂时没有可选酒店，请补充住宿片区或说明自行安排。')
    if stage == 'stop':
        from .operation import stop_operation
        pending = stop_operation(journey)
        if pending:
            number, slot = pending['day'], pending['place_index']
            if pending['action'] != 'confirm_stop':
                return prefix + f"第{number}天第{slot}站" + _verification_prompt(pending)
            return prefix + f"还需选择第{number}天第{slot}站的具体地点。请在最新行程卡中选择。"
    return ''


_CHOICE_OBJECT = (
    r'(?:(?:第?[一二三四五六七八九十\d]+|各|每|所有|全部|几|这几|每一|下一)?站(?:点|名|位置|地点)?|车站|终点站|起点站'
    r'|景点|地点|路线|方案|行程|酒店|位置|目的地|旅游景点|游玩地点|旅行地点|出行方式|景区|景点位置|游玩景点|景点地址)'
)
_PROGRESS = re.compile(
    r'(?:确认|是的?|好的?|继续|下一步|(?:这趟|这次|行程|现在)?还(?:差|缺)(?:什么|啥|哪些)(?:信息|步骤)?'
    r'|还(?:要|需要)(?:我)?(?:选|选择|确认|补充)什么|(?:现在|当前)?(?:行程|任务)?进度(?:如何|怎么样)?'
    r'|(?:这|我|我们)?(?:不是|不是都|不都|都)?(?:已经|刚才)?(?:选|选择|确认)(?:好|过|完)?'
    rf'(?:了?{_CHOICE_OBJECT})?了(?:吗|么|啊|呀|吧)?'
    r'|(?:你|系统)?(?:是不是|怎么|为什么)?(?:又)?(?:没记住|忘了|忘记了)(?:之前的|刚才的)?(?:选择|行程|安排)?'
    r'|(?:当前|这次|这个|刚才的)?(?:对话的?)?上下文(?:理解|记忆|好像|存在|有|出了|出现|的|严重|很大|一些|个|什么|了){0,6}问题(?:了|吗)?'
    rf'|为什么(?:还|又)?(?:要|需要|让)(?:我)?(?:再|重新)?(?:选|选择|确认){_CHOICE_OBJECT}?'
    r'|为什么(?:还)?没有(?:生成)?报告)[。！？!?]*'
)


# Every clause must be a progress inquiry. In particular, "好的，取消" and
# "我选过了，第二天改去..." are not just acknowledgements.
_PROGRESS_PREFIX = re.compile(
    r'^(?:请问|麻烦|请)?(?:帮我)?(?:看一下|看看|核对一下|查一下|说一下)?'
    r'(?:(?:当前|现在)(?:的)?)?'
)
_NEXT_STEP = re.compile(
    r'(?:(?:下一步|接下来)(?:要|该|应该)?(?:怎么做|做什么|怎么办|选什么)?'
    r'|(?:已经)?到哪一步了?|(?:行程|任务)?进度(?:怎么样|如何)?了?'
    r'|还(?:差|缺|剩)(?:哪一步|哪几步|哪些步骤|哪项|哪些项)'
    r'|(?:还(?:差|剩|缺))?哪(?:一|几)?天(?:还)?没(?:有)?(?:选|确认|填|安排)(?:好|地点|景点)?'
    r'|(?:我|我们)?还(?:要|需要|得)(?:我)?(?:选|选择|确认|补|补充)(?:什么|哪些|哪几个)(?:信息|内容|地点|景点|站)?'
    r'|(?:怎么|为什么)(?:又|还|还要|一直)?(?:让|需要|要)(?:我)?(?:再|重复|重新)?(?:选|选择|确认)(?:地点|景点|站)?)'
    r'(?:呢|呀|啊|吗)?'
)
_SELECTED_PLACES = re.compile(
    r'(?:我|我们)?(?:已|已经)?(?:选择|选|确认)(?:好|过|完)?'
    r'(?:了?(?:哪些|什么|哪几个|哪几)(?:景点|地点|站)|的(?:地点|景点|站)(?:有哪些|是什么|是哪几个|还在吗|呢))'
)
_DAY_STATUS = re.compile(r'(?:是不是|还)?(?:没|没有)(?:选|填|确认|安排)(?:好|地点|景点)?(?:了)?(?:吗|呢)?')


def _progress_query(text, rows):
    """Return (is_progress, requested_day, show_choices) within a live journey."""
    if len(text) > 180:
        return False, None, False
    parts = [part.strip() for part in re.split(r'[，,。！？!?；;]+', text) if part.strip()]
    if not parts or len(parts) > 3:
        return False, None, False
    focus, choices = None, False
    for part in parts:
        part = _PROGRESS_PREFIX.sub('', part, count=1)
        day = _ORDINAL.match(part)
        if day:
            number = _days(day[1] + '天')
            if (number not in {row['day'] for row in rows} or focus not in (None, number)):
                return False, None, False
            focus = number
            part = part[day.end():].strip()
        part = re.sub(r'^(我|我们)?(?:刚刚|刚才)', r'\1', part)
        if _SELECTED_PLACES.fullmatch(part):
            choices = True
        elif not (_PROGRESS.fullmatch(part) or _NEXT_STEP.fullmatch(part)
                  or (day and _DAY_STATUS.fullmatch(part))):
            return False, None, False
    return True, focus, choices


def _selection_summary(task, rows, focus):
    """Only repeat public names corroborated by the current task's confirmed choices."""
    from .journey import _safe_name
    confirmed = task['itinerary'].get('confirmed_places')
    summaries = []
    for row in rows:
        if focus is not None and row['day'] != focus:
            continue
        saved = confirmed.get(str(row['day'])) if isinstance(confirmed, dict) else None
        if not isinstance(saved, dict):
            continue
        names = []
        for point in row.get('places', []):
            choice = saved.get(str(point['place_index']))
            name = point.get('name')
            if (not isinstance(choice, dict) or not isinstance(name, str) or not name
                    or _safe_name(name) != name or not re.fullmatch(r'[\w·（）() -]{2,30}', name)
                    or re.search(r'小区|号楼|住址|地址|室$|朋友家|同事家', name)):
                continue
            if (point.get('selection_status') == 'user_confirmed'
                    and point.get('provenance') == 'user_confirmation'
                    and point.get('status') == 'verified'
                    and all(point.get(k) and point[k] == choice.get(k) for k in
                            ('id', 'city', 'name', 'place_index', 'selection_status', 'provenance', 'status'))):
                names.append(name)
        if names:
            summaries.append(f"第{row['day']}天已选地点有" + '、'.join(names[:10]) + '。')
    return ''.join(summaries[:5]) or '暂时无法核对已选地点的名称，请以最新行程卡为准。'


def _progress_turn(state, text, user_id, conversation_id):
    if state.get('expected_slot') or state.get('travel_intake'):
        return None
    task = _owned_task(state, user_id, conversation_id)
    journey = _current_journey(task)
    if not journey or journey.get('choice_stage') not in ('missing', 'stop', 'hotel'):
        return None
    from agent.routing.demand import Demand
    if journey['choice_stage'] == 'stop' and re.match(
            r'^(?:请|麻烦)?(?:帮我)?(?:先)?(?:暂停(?:一下)?(?:行程|任务|旅行|规划)|'
            r'(?:反馈|上报)(?:一下|下)?(?:[：:，, ]|这|当|本|问题|异常)|'
            r'(?:记录|标记)(?:一下|下)?(?:这[个次段]?|当前|本次|本轮|一个)?'
            r'(?:问题|异常|错误|(?:会话|对话).{0,20}(?:异常|问题|错误|丢失)))', text):
        return Demand(domain='general', act='clarify', intent='feedback', relation='interrupt',
                      message=text, rule='itinerary_feedback_pause',
                      question='行程已暂停，已选地点和待核验站点均保留。这条消息没有自动提交为问题报告。'
                               '登录后可在对应回答下方提交反馈。回复“继续行程”可恢复。')
    report = re.fullmatch(
        r'(?:请|帮我|麻烦)?(?:记录|标记|反馈|上报)(?:一下|下)?(?:当前|这次|这段|本次|本轮)?(?:会话|对话)'
        r'(?:(?:为|是|存在|有)(?:异常|错误|问题|失败)(?:会话|对话)?)?[，,。；; ]*'
        r'(?:当前|本轮|对话的?)?(?:上下文|记忆|理解)(?:存在|出现|有|严重|发生|了|的){0,4}(?:问题|异常|错误|丢失)[。！!]*', text)
    rows = _progress_days(journey)
    progress, focus, choices = _progress_query(text, rows)
    if not (report or progress):
        return None
    reply = itinerary_progress(journey)
    if not reply:
        return None
    if report:
        reply = '你在反馈上下文异常。这条消息没有自动提交为问题报告。登录后可在有问题的回答下方提交反馈。' + reply
    elif choices:
        reply = _selection_summary(task, rows, focus) + reply
    elif '上下文' in text:
        reply = '我先核对已保存的行程进度。' + reply
    gaps = [r['day'] for r in rows if _empty_day(r)]
    routing = {}
    if journey.get('choice_stage') == 'missing' and len(gaps) == 1 and not report:
        routing = {'missing_day': gaps[0], 'version': task['version'], 'task_id': task['task_id']}
    return Demand(domain='travel', act='clarify', intent='travel_planning', relation='continue',
                  message=text, question=reply, rule='itinerary_progress', routing=routing)


def confirmed_trip_review(store, text, *, user_id, conversation_id, state=None, focus_out=None):
    """Answer scoped questions about saved choices without starting a new plan."""
    if (state is None and not store) or not isinstance(text, str) or len(text) > 80:
        return None
    question = re.sub(r'\s+', '', text).rstrip('。？！?!')
    question = _PROGRESS_PREFIX.sub('', question, count=1)
    day = _ORDINAL.match(question)
    if day:
        question = question[day.end():]
    choices = bool(_SELECTED_PLACES.fullmatch(question))
    duration = bool(re.fullmatch(
        r'(?:(?:我|我们)的|本次|这次|这趟|整个)?(?:行程|游玩|游览|玩|逛)?'
        r'(?:大概|一共|总共|大约|预计)?(?:要|需要|花|需|用时)(?:多长时间|多久|几小时|几个小时)(?:呢|啊)?',
        question) and (day or '行程' in question))
    if not choices and not duration:
        return None
    if state is None:
        state = store.load(user_id, conversation_id)
    if state.get('expected_slot') or state.get('travel_intake'):
        return None
    task = _owned_task(state, user_id, conversation_id)
    journey = _current_journey(task)
    rows = _progress_days(journey)
    if not rows or journey.get('choice_stage') or not isinstance(journey.get('choice_progress'), dict):
        return None
    focus = _days(day[1] + '天') if day else None
    if day and focus not in {r['day'] for r in rows}:
        return None
    from .itinerary_plan_check import check_itinerary
    from .selection import first_pending_stop
    progress, coverage = journey['choice_progress'], journey.get('coverage') or {}
    model = task['itinerary']
    if (not isinstance(coverage, dict) or coverage.get('partial') is not False
            or coverage.get('status') != 'verified' or not progress.get('total')
            or progress.get('total') != progress.get('confirmed') or progress.get('remaining') != 0
            or progress['total'] != coverage.get('places_verified') or first_pending_stop(journey)
            or (journey.get('hotel_choice_required') and not journey.get('selected_hotel'))
            or check_itinerary(task, model, journey).problems):
        return None
    if focus and focus_out is not None:
        focus_out.update(kind='day', task_id=task['task_id'], version=task['version'], day=focus)
    if choices:
        return _selection_summary(task, rows, focus)
    from .time_bound import assess_time_bound, render_time_bound
    record = assess_time_bound(task, model, journey)
    if focus is not None:
        focused = [d for d in record['days'] if d['day'] == focus]
        if not focused:
            return '这一天还没有可核对的用时记录，暂时无法估算。'
        record = dict(record, days=focused, status=focused[0]['status'])
    return render_time_bound(record).strip() or '这次行程还缺少可核对的停留和交通用时，暂时无法估算。'


def _specific_public_stop(name, city):
    from .journey import _safe_name, _city
    from .request import _city_names
    return bool(city and isinstance(name, str) and _safe_name(name) == name
                and re.fullmatch(r'[\w·（）() -]{2,24}', name)
                and not re.search(r'请填写|待补充|景点全名|地点名称|新地点|随便|随意|取消|它|什么|哪里|还是|或者?|以及|再去|然后|不去|附近|小区|室$|号楼|住址|地址|家里|朋友家|同事家|室友家'
                                 r'|(?:园|景区|湖|馆|山|塔|寺|桥|门|街|城)(?:和|及|跟)|吗$|呢$|可以|怎么样|是否|出差|上班|几天|多少钱', name)
                and not any(name.startswith(alias) and _city(city) != normalized
                            for alias, (normalized, _) in _city_names().items()))


def _gap_model(task, day, name):
    """Merge one explicit place only. The map and confirmation stages still run normally."""
    from .proposal import parse_proposal, install_proposal, day_constraints, ProposalError

    journey = _current_journey(task)
    rows = _progress_days(journey)
    if not rows or journey.get('choice_stage') != 'missing':
        return None
    model = deepcopy(task['itinerary'])
    row = next((entry for entry in rows if entry['day'] == day), None)
    if (not row or not _empty_day(row) or (model.get('confirmed_places') or {}).get(str(day))
            or (model.get('day_stops') or {}).get(str(day)) or model.get('proposal_error')):
        return None
    city, _ = day_constraints(model, day)
    if not _specific_public_stop(name, city) or not re.fullmatch(r'[\w·（）()]{2,24}', name):
        return None
    previous = model.get('proposal')
    try:
        if previous is None:
            # Materialize only legacy public names that were actually offered. Never
            # parse free-form narration as new instructions or provider evidence.
            previous = {'schema_version': 1, 'days': [
                {'day': d['day'], 'city': d.get('city'),
                 'stops': [{'name': n} for n in d['requested_places']]}
                for d in rows if d.get('requested_places')]}
        if isinstance(previous, dict) and previous.get('days') == [] and previous.get('schema_version') == 1:
            previous = {'schema_version': 1, 'days': [], 'assumptions': previous.get('assumptions', [])}
        else:
            previous = parse_proposal(previous, model)
        existing = {d['day']: [stop['name'] for stop in d['stops']] for d in previous['days']}
        if (day in existing or existing != {d['day']: d['requested_places'] for d in rows if d.get('requested_places')}
                or any(d.get('places') and not d.get('requested_places') for d in rows)):
            return None
        model['proposal'] = previous
        model.setdefault('day_stops', {})[str(day)] = {'stops': [name], 'source': 'user_update'}
        proposal = parse_proposal({'schema_version': 1, 'assumptions': previous['assumptions'],
            'days': [{'day': day, 'city': city, 'stops': [{'name': name}]}]}, model, allowed_days=[day])
        install_proposal(model, proposal, allowed_days=[day])
    except ProposalError:
        return None
    model.setdefault('day_suggestions', {}).pop(str(day), None)
    model['invalidated_days'] = [day]
    model['patches'] = [*(model.get('patches') or []), {'op': 'fill_missing_day', 'day_index': day}]
    return model


def _replace_pending_stop(task, day, index, name):
    """Change only the pending slot in a copy of the owned, versioned proposal."""
    from .journey import _city, _match_key
    from .proposal import day_constraints, parse_proposal
    from .selection import first_pending_stop

    current = _current_journey(task)
    rows = _progress_days(current)
    if (not rows or current.get('choice_stage') != 'stop'
            or type(day) is not int or type(index) is not int
            or first_pending_stop(current) != {'day': day, 'place_index': index}):
        raise ValueError('stale or invalid pending stop')
    model = deepcopy(task['itinerary'])
    row = next(d for d in rows if d['day'] == day)
    names = row.get('requested_places') or []
    city, required = day_constraints(model, day)
    confirmed = (model.get('confirmed_places') or {}).get(str(day)) or {}
    if (not 1 <= index <= len(names) or str(index) in confirmed or model.get('proposal_error')
            or not _specific_public_stop(name, city) or _city(row.get('city')) != _city(city) or name in names
            or any(_match_key(p.get('name'), city) == _match_key(name, city)
                   for p in confirmed.values() if isinstance(p, dict))):
        raise ValueError('invalid replacement for this day')

    # Only legacy rows lacking a structured proposal need reconstruction.
    raw = model.get('proposal')
    if 'proposal' not in model:
        raw = {'schema_version': 1, 'days': [
            {'day': d['day'], 'city': d.get('city'),
             'stops': [{'name': n} for n in d['requested_places']]}
            for d in rows if d.get('requested_places')]}
    proposal = parse_proposal(raw, model)
    entry = next((d for d in proposal['days'] if d['day'] == day), None)
    if entry is None or [stop['name'] for stop in entry['stops']] != names:
        raise ValueError('stale scheduled stops')
    entry['stops'][index - 1] = {'name': name}
    # Do not turn the other recommendations into explicit user constraints.
    if required:
        stops = model['day_stops'][str(day)]['stops']
        stops[len(stops) - len(required) + index - 1] = name
    model['proposal'] = parse_proposal(proposal, model)
    model.setdefault('day_suggestions', {}).pop(str(day), None)
    model['invalidated_days'] = [day]
    model['patches'] = [*(model.get('patches') or []),
                        {'op': 'replace_pending_stop', 'day_index': day, 'place_index': index}]
    return model


_STOP_EDIT = re.compile(
    r'(?:现在|我想|请|麻烦)?(?:帮我)?(?:把)?\s*'
    r'(?:(?:第(' + _NUM + r')(?:天|日)\s*)?第(' + _NUM + r')站|这一?站|当前(?:这)?站|本站)'
    r'\s*(?:改为|改成|换成|更正为|改去)[:：\s]*([^，,。；;！？!?]{2,26}?)(?:吧)?[。！!]*')
_PLACE_SUFFIX = re.compile(r'(?:景区|广场|故宫|长城|古镇|公园|步行街|[湖馆山塔寺桥门街城宫滩岛峰谷洞泉台村园])$')


def _stop_edit(text, state, base):
    """Parse one target. A bare place can only fill a live, candidate-free stop."""
    from .operation import stop_operation
    current = _current_journey(base)
    operation = (stop_operation(current) if _progress_days(current)
                 and current.get('choice_stage') == 'stop'
                 and not state.get('expected_slot') and not state.get('travel_intake') else None)
    match = _STOP_EDIT.fullmatch(text)
    if match:
        if not match[1] and not operation:
            return None
        day = _days(match[1] + '天') if match[1] else operation['day']
        index = _days(match[2] + '天') if match[2] else operation['place_index']
        name = match[3].strip()
        if name[0:1] in {'“', '「', '"', '‘', "'"} and (name[0], name[-1]) in (
                ('“', '”'), ('「', '」'), ('"', '"'), ('‘', '’'), ("'", "'")):
            name = name[1:-1].strip()
        return day, index, name
    if not operation or operation['action'] == 'confirm_stop':
        return None
    name = text.rstrip('。！!').strip()
    # Avoid stealing unrelated questions, requests, route changes and personal facts.
    if (not _PLACE_SUFFIX.search(name) or not re.fullmatch(r'[\u4e00-\u9fff·（）()]{2,24}', name)
            or re.search(r'我|你|去|如果|现在|暂时|能否|想|别|不要|昨天|今天|明天|换|改|从|到|(?:第|这).+站', name)):
        return None
    return operation['day'], operation['place_index'], name


def itinerary_turn(state, text, *, user_id, conversation_id):
    """Return a scoped Demand for an itinerary edit/advisory, or leave routing alone."""
    from agent.routing.demand import Demand
    text = str(text or '').strip()
    progress = _progress_turn(state, text, user_id, conversation_id)
    if progress is not None:
        return progress
    if not state.get('expected_slot') and not state.get('travel_intake'):
        from .styles import STYLES, choice as style_choice, nightly_limit
        explicit_style = any(
            text.startswith(('我选' + name, '改选' + name, '换成' + name, '改为' + name, '选' + name))
            for name, *_ in STYLES.values()
        ) or text.startswith(('我选自由组合', '改选自由组合', '换成自由组合', '改为自由组合', '选自由组合'))
        chosen_style = style_choice(text) if explicit_style else None
        if chosen_style:
            base = _base(state, user_id, conversation_id)
            model = (base or {}).get('itinerary') or {}
            has_confirmed_stops = any(
                isinstance(day_map, dict) and day_map
                for day_map in (model.get('confirmed_places') or {}).values()
            )
            if base and not has_confirmed_stops:
                patch = {
                    'op': 'set_trip_style', 'trip_style': chosen_style,
                    'base_task_id': base['task_id'], 'base_version': base.get('version', 1),
                    'user_id': str(user_id), 'conversation_id': str(conversation_id),
                }
                limit = nightly_limit(text)
                if limit:
                    patch['nightly_limit'] = limit
                return Demand(domain='travel', act='update', intent='travel_planning',
                              relation='continue', message=text, evidence=text[:300],
                              rule='itinerary_style_switch', itinerary_change=patch)
    last = state.get('last_decision') or {}
    if (last.get('rule') == 'itinerary_progress' and not state.get('expected_slot')
            and not state.get('travel_intake')):
        hint = last.get('routing') or {}
        task = _owned_task(state, user_id, conversation_id)
        short = re.fullmatch(r'(?:那就|那|就)?(?:去|前往|安排)\s*([\w·（）()]{2,24}?)(?:吧)?[。！!]*', text)
        if (task and short and isinstance(hint, dict) and type(hint.get('missing_day')) is int
                and hint.get('task_id') == task.get('task_id') and hint.get('version') == task.get('version')
                and re.search(r'景区|广场|故宫|长城|古镇|[园湖馆山塔寺桥门街城宫滩岛峰谷洞泉台村]$', short[1])
                and _gap_model(task, hint['missing_day'], short[1]) is not None):
            return Demand(domain='travel', act='update', intent='travel_planning', relation='continue',
                          message=text, evidence=text[:300], rule='itinerary_fill_missing_day',
                          itinerary_change={'op': 'fill_missing_day', 'day_index': hint['missing_day'],
                              'name': short[1], 'base_task_id': task['task_id'], 'base_version': task['version'],
                              'user_id': str(user_id), 'conversation_id': str(conversation_id)})
    task = _owned_task(state, user_id, conversation_id)
    if task and not state.get('expected_slot') and not state.get('travel_intake'):
        from .operation import stop_operation
        current = _current_journey(task)
        if (text.rstrip('。！!') in ('重新核验本站', '重查本站', '重新核验这站')
                and current and current.get('choice_stage') == 'stop'):
            operation = stop_operation(current)
            if operation and operation['action'] == 'verify_stop':
                return Demand(domain='travel', act='update', intent='travel_planning', relation='continue',
                              message=text, rule='itinerary_pending_retry')
        replacement = _stop_edit(text, state, task)
        if replacement:
            base = task
            day_no, stop_no, name = replacement
            journey = (base.get('itinerary') or {}).get('journey') or {}
            day = next((item for item in journey.get('days') or [] if item.get('day') == day_no), None)
            names = list(day.get('requested_places') or []) if isinstance(day, dict) else []
            unresolved = next((item for item in (day.get('unresolved_places') or [])
                               if item.get('place_index') == stop_no and item.get('status') == 'unmatched'
                               and not item.get('candidate_alternatives')), None) if isinstance(day, dict) else None
            confirmed = ((base.get('itinerary') or {}).get('confirmed_places') or {}).get(str(day_no)) or {}
            if journey.get('choice_stage') == 'stop':
                pending = stop_operation(current) if current else None
                if (pending and (day_no, stop_no) == (pending['day'], pending['place_index'])
                        and (name == pending['target_name'] or (not _STOP_EDIT.fullmatch(text)
                             and pending['target_name'].endswith(name)))):
                    return Demand(domain='travel', act='clarify', intent='travel_planning', relation='continue',
                                  message=text, question=itinerary_progress(journey),
                                  rule='itinerary_pending_replacement_guard')
                try:
                    _replace_pending_stop(base, day_no, stop_no, name)
                except ValueError:
                    pass
                else:
                    patch = {'op': 'replace_pending_stop', 'day_index': day_no, 'place_index': stop_no,
                             'name': name, 'base_task_id': base['task_id'], 'base_version': base['version'],
                             'user_id': str(user_id), 'conversation_id': str(conversation_id)}
                    return Demand(domain='travel', act='update', intent='travel_planning',
                                  relation='continue', message=text, rule='itinerary_pending_replacement',
                                  itinerary_change=patch)
                return Demand(domain='travel', act='clarify', intent='travel_planning', relation='continue',
                              message=text, question='请只修改当前待选站，并填写同城、不重复的公共景点名称。',
                              rule='itinerary_pending_replacement_guard')
            if (unresolved and 1 <= stop_no <= len(names) and not confirmed
                    and not any(mark in name for mark in ('请填写', '待补充', '[', ']'))):
                stops = list(names); stops[stop_no-1] = name
                patch = {'op': 'set_day_stops', 'day_index': day_no, 'stops': stops,
                         'base_task_id': base['task_id'], 'base_version': base.get('version', 1),
                         'user_id': str(user_id), 'conversation_id': str(conversation_id)}
                return Demand(domain='travel', act='update', intent='travel_planning',
                              relation='continue', message=text, evidence='用户更正未匹配地点',
                              rule='itinerary_unmatched_place_correction', itinerary_change=patch)
            return Demand(domain='travel', act='clarify', intent='travel_planning',
                          relation='continue', message=text,
                          question='这站当前没有可直接更名的未匹配地点，或已有地点确认。请先打开最新行程核对站点，再说明要修改的整天顺序。',
                          rule='itinerary_unmatched_place_correction_guard')
    # Even a malformed or compound single-stop request must not delete a whole day.
    if (task and re.search(r'第' + _NUM + r'站', text)
            and re.search(r'改为|改成|改去|更正|换成|替换|换到', text)):
        return Demand(domain='travel', act='clarify', intent='travel_planning', relation='continue',
                      message=text, question='我会保留已选地点。请只说明当前待选站要换成哪个公共景点。',
                      rule='itinerary_pending_replacement_guard')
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
        # “第1天去…，第2天不变” contains only one edit. Do not drop a second
        # actual change, a negation, or an attempt to preserve the edited day.
        unchanged = re.fullmatch(r'([^，,。]+)[，,]\s*第(' + _NUM + r')(?:天|日)(?:保持|维持)?不变[。！!]*', text)
        if unchanged and ordinal and type(days) is int:
            fixed = _days(unchanged[2] + '天')
            if fixed == _days(ordinal[1] + '天'):
                return reply('clarify', f'第{fixed}天是要更换地点，还是维持不变？我先保留已选地点。')
            if (fixed and fixed <= days and fixed != _days(ordinal[1] + '天')
                    and len(_ORDINAL.findall(unchanged[1])) == 1 and '最后一天' not in unchanged[1]):
                referenced_days.discard(fixed)
        if len(referenced_days) > 1:
            return reply('clarify', '你提到了多天的调整。请先说明要修改哪一天及地点顺序，我会保留其他天的安排。')
        day = _days(ordinal[1] + '天') if ordinal else days
        if not day or not days:
            return reply('clarify', '这次行程一共安排几天？确认总天数后，我再修改对应那一天。')
        if day > days:
            return reply('clarify', f'当前行程共{days}天，第{day}天超出范围。若要延长，请先说明总共改成几天。')
        if re.search(r'取消|删除|不去', text[:ordinal.start()] if ordinal else text) and not re.search(r'改去|改成|改为', text):
            return reply('clarify', f'第{day}天要删除哪个地点，之后保留什么安排？我会先保留原行程。')
        gap = _current_journey(base)
        if (gap and gap.get('choice_stage') == 'missing' and not state.get('travel_intake')
                and any(row['day'] == day and _empty_day(row) for row in _progress_days(gap))):
            direct = re.fullmatch(r'(?:我|我们)?第' + _NUM + r'(?:天|日)\s*(?:想去|去|前往|改去|安排)\s*'
                                  r'([^，,。！？!?]{2,24})[。！!]*', unchanged[1] if unchanged else text)
            if direct:
                name = direct[1].strip()
                from .request import normalize_city
                if _gap_model(base, day, name) is not None:
                    patch.update(op='fill_missing_day', day_index=day, name=name)
                    return Demand(domain='travel', act='update', intent='travel_planning', relation='continue',
                                  message=text, evidence=text[:300], rule='itinerary_fill_missing_day',
                                  itinerary_change=patch)
                if not normalize_city(name)[0]:
                    return reply('clarify', f'第{day}天还未更新。请提供一个同城的公共景点名称，其他天的选择会保留。')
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
        if new_days == days:
            prompt = itinerary_progress(_current_journey(base))
            return Demand(domain='travel', act='clarify', intent='travel_planning', relation='continue',
                          message=text, question=f'当前行程已是{days}天，原有安排已保留。' + prompt,
                          rule='itinerary_duration_unchanged')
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
    if patch.get('op') == 'replace_pending_stop':
        if (set(patch) != {'op', 'day_index', 'place_index', 'name', 'base_task_id', 'base_version',
                          'user_id', 'conversation_id'} or type(patch['base_version']) is not int):
            raise ValueError('invalid pending replacement')
        model = _replace_pending_stop(task, patch['day_index'], patch['place_index'], patch['name'])
        result.update(itinerary=model, task_kind='itinerary')
        return result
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
    if patch.get('op') == 'fill_missing_day':
        day, name = patch.get('day_index'), patch.get('name')
        if type(day) is not int or not isinstance(name, str):
            raise ValueError('invalid day or place')
        filled = _gap_model(task, day, name)
        if filled is None:
            raise ValueError('stale or invalid day update')
        result.update(itinerary=filled, task_kind='itinerary')
        return result
    if patch.get('op') == 'select_poi':
        from .selection import selected_point
        point = selected_point(task, patch.get('selection'))
        day = patch['selection']['day']
        model.setdefault('confirmed_places', {}).setdefault(str(day), {})[str(point['place_index'])] = point
        invalidated = [day]
    elif patch.get('op') == 'select_poi_batch':
        from .selection import selected_points_batch
        points = selected_points_batch(task, patch.get('selection'))
        inv_set = set()
        for pt in points:
            d = pt.pop('day')
            model.setdefault('confirmed_places', {}).setdefault(str(d), {})[str(pt['place_index'])] = pt
            inv_set.add(d)
        invalidated = sorted(inv_set)
    elif patch.get('op') == 'select_hotel':
        action = patch.get('selection') or {}
        # The selection resolver has already validated ownership, task version,
        # provider evidence and city. Recheck the ID against the copied base.
        hotel = next((item for item in ((task.get('itinerary') or {}).get('journey') or {}).get('hotels') or []
                      if isinstance(item, dict) and item.get('id') == action.get('hotel_id')
                      and item.get('status') == 'verified' and item.get('source') == '高德地点检索 API'), None)
        if hotel is None:
            raise ValueError('stale hotel evidence')
        model['selected_hotel'] = deepcopy(hotel)
        invalidated = []
    elif patch.get('op') == 'set_day_stops':
        day = patch.get('day_index')
        if type(day) is not int or not 1 <= day <= (model.get('duration_days') or 0):
            raise ValueError('day outside itinerary')
        stops = patch.get('stops')
        if not isinstance(stops, list) or not 1 <= len(stops) <= 12 or any(not isinstance(p, str) or not 1 < len(p) <= 24 for p in stops):
            raise ValueError('invalid itinerary stops')
        from .request import normalize_city
        old_day_stops = (model.get('day_stops') or {}).get(str(day), {}).get('stops') or []
        base_city_norm, _ = normalize_city(model.get('base_city'))
        old_anchor_city, _ = normalize_city(old_day_stops[0]) if old_day_stops else (base_city_norm, None)
        new_anchor_city, _ = normalize_city(stops[0]) if stops else (None, None)
        anchor_drifted = bool(new_anchor_city and new_anchor_city != (old_anchor_city or base_city_norm))
        model['day_stops'][str(day)] = {'stops': list(stops), 'source': 'user_update'}
        # An overnight connection may change, but it does not revoke next-day choices
        # unless a cross-city anchor drift invalidates downstream stops lacking an explicit city.
        invalidated = [day]
        if anchor_drifted:
            for later_day in range(day + 1, (model.get('duration_days') or 0) + 1):
                later_stops = (model.get('day_stops') or {}).get(str(later_day), {}).get('stops') or []
                later_explicit_city, _ = normalize_city(later_stops[0]) if later_stops else (None, None)
                if not later_explicit_city:
                    invalidated.append(later_day)
        elif (day < model['duration_days'] and not (model.get('confirmed_places') or {}).get(str(day + 1))
                and not (model.get('day_stops') or {}).get(str(day + 1))):
            invalidated.append(day + 1)
    elif patch.get('op') == 'set_duration':
        count = patch.get('duration_days')
        if type(count) is not int or not 1 <= count <= 90:
            raise ValueError('invalid itinerary duration')
        previous = model.get('duration_days') or 0
        model['duration_days'] = count
        model['evidence']['duration_days'] = 'user_update'
        if count < previous:
            # Discard removed days completely, including old candidates. A later
            # extension must not resurrect an earlier choice or stale map route.
            for key in ('day_stops', 'day_suggestions', 'confirmed_places'):
                model[key] = {k: v for k, v in (model.get(key) or {}).items()
                              if str(k).isdigit() and 1 <= int(k) <= count}
            model.pop('journey', None)
            if count == 1 and model.get('trip_scope') != 'overnight':
                model.pop('selected_hotel', None)
        boundary = max(1, min(previous, count))
        protected = ((model.get('confirmed_places') or {}).get(str(boundary))
                     or (model.get('day_stops') or {}).get(str(boundary)))
        invalidated = list(range(boundary + int(bool(protected)), count + 1))
    elif patch.get('op') == 'set_trip_style':
        from .styles import STYLES
        style = patch.get('trip_style')
        if style not in (*STYLES, 'flexible'):
            raise ValueError('invalid trip style')
        if any(isinstance(v, dict) and v for v in (model.get('confirmed_places') or {}).values()):
            raise ValueError('cannot switch trip style after stop confirmation')
        model['trip_style'] = style
        if type(patch.get('nightly_limit')) is int and patch['nightly_limit'] > 0:
            model['nightly_limit'] = patch['nightly_limit']
        model.pop('journey', None)
        model.pop('proposal', None)
        model.pop('proposal_error', None)
        model.pop('proposal_error_code', None)
        model.pop('proposal_legacy_days', None)
        model['day_suggestions'] = {}
        invalidated = []
    else:
        raise ValueError('unsupported itinerary change')
    for day in invalidated:
        if patch.get('op') not in ('select_poi', 'select_poi_batch'):
            model.setdefault('day_suggestions', {}).pop(str(day), None)
            model.setdefault('confirmed_places', {}).pop(str(day), None)
    if patch.get('op') not in ('select_poi', 'select_poi_batch') and isinstance(model.get('journey'), dict) and invalidated:
        inv_set = set(invalidated)
        for jday in model['journey'].get('days') or []:
            if isinstance(jday, dict) and jday.get('day') in inv_set:
                jday['legs'] = []
                jday['legs_invalidated'] = True
        model['journey'].pop('transfers', None)
        model['journey'].pop('connections', None)
    if patch.get('op') not in ('select_poi', 'select_poi_batch') and 'proposal' in model:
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
    if model.get('accommodation_request') in ('recommend', '推荐'):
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
