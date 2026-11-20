"""出行澄清问卷(P18):行程请求缺关键槽位时一次一问地补齐,补齐后再出方案。

与节能补数问卷(agent.energy.intake)同构:算缺项 → 出题 → 只解析这一槽的答案。
三处差异:
  * 出行槽位只问「本次行程是否成立」的关键项(天数 / 出发日期 / 出发地 / 住宿);
  * 能用工具取到的信息(定位、天气、景点 POI、酒店候选)由工具取,不问用户;
  * 答案写回本会话的出行任务信封(request_state / itinerary),不是永久画像。

约束:
  * 解析不出的回答不写槽位 —— 不猜、不把别的槽位的数字写进来;
  * 用户明说「跳过 / 直接给方案」立刻结束问卷,按原有假设出方案;
  * 问卷最多问 MAX_QUESTIONS 个问题,答不完也要能出方案。
"""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

from agent.slots import SlotRegistry, SlotSpec, parse_slots
from .request import _clean_place, _days, normalize_city

# (field, question, example, kind);顺序即提问顺序:先定行程规模,再定时间与落点。
TRAVEL_INTAKE_FIELDS = (
    ("days", "这次打算在{city}待几天？", "2 或 2天", "blocker"),
    ("trip_date", "打算哪天出发？写“明天”“这周六”或具体日期都行。", "11月22日", "blocker"),
    ("origin", "你从哪里出发？填个车站或小区名就行；也可以说“当前位置”，我用定位。", "北京南站", "blocker"),
    ("lodging", "住宿怎么安排：{city}住哪个片区，还是要我帮你挑几个候选？", "住新街口附近", "basis"),
)
MAX_QUESTIONS = 4
# 连续多少次解析不出答案后停止追问(按假设出方案),别把用户困在问卷里。
MAX_INTAKE_ATTEMPTS = 3
FIELD_INDEX = {field: (question, example, kind) for field, question, example, kind in TRAVEL_INTAKE_FIELDS}

_SKIP_PATTERN = re.compile(r"(?:跳过|算了|先出方案|直接(?:给|出|来)?(?:方案|计划)|出方案吧|不用问(?:了)?|别问了|够了|可以了)")
_UNKNOWN_PATTERN = re.compile(r"(?:不知道|不清楚|不了解|不确定|没量过|没测过|说不好|记不清|忘了)")
_QUESTION_CUES = re.compile(r"[？?]|吗|是否|是不是|有没有|能不能|为什么|为何|怎么|如何|多少|"
                            r"什么意思|解释|没听懂|第\s*(?:\d+|[一二三四五六七八九十]+)\s*[条项步点个]")
_CURRENT_WORDS = ("当前位置", "现在位置", "我现在这里", "我这里", "这里", "此处", "我的位置", "定位")
_HOME_WORDS = ("家", "我家", "家里", "家中", "住处", "住所")
_RECOMMEND_WORDS = ("你推荐", "帮我推荐", "帮我找", "帮我选", "帮我挑", "你挑", "挑几个",
                   "你安排", "你定", "推荐一下", "随便", "都行")
_ROUND_TRIP_WORDS = ("当天往返", "当天回", "不过夜", "不住宿", "当日返回", "早出晚归")
_OVERNIGHT_WORDS = ("过夜", "住一晚", "住两晚", "住宿", "住酒店", "住一晚还是")
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
           "八": 8, "九": 9, "十": 10, "天": 1, "日": 1}
_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6, "1": 0, "2": 1,
            "3": 2, "4": 3, "5": 4, "6": 5, "7": 6}
_TRIP_WORDS = re.compile(r"旅游|旅行|游玩|去玩|度假|住|几天|日程|行程|游")
_DATE_TOKENS = re.compile(r"今天|今日|今晚|明天|明日|明早|后天|大后天|本周末|这周末|周末|"
                           r"(?:下周|下星期|本周|这周|这星期|周|星期)[一二三四五六日天]|"
                           r"\d{1,2}月\d{1,2}[日号]|20\d{2}[-/年]\d{1,2}[-/月]\d{1,2}日?|"
                           r"[0-9一二两三四五六七八九十]+\s*(?:天|日)(?:后|以后)|"
                           r"上午|下午|晚上|中午|早上|夜里|凌晨")
_LODGING_TOKENS = re.compile(r"住宿|住一晚|住两晚|过夜|不过夜|当天往返|当天回|当日返回|不住宿|"
                             r"早出晚归|住在|酒店|民宿|宾馆|旅馆|住")
_ORIGIN_BLOCK = re.compile(r"推荐|景点|门票|预算|玩法|玩|吃什么|美食|节奏|偏好|喜欢")
# 只有像地点的字符串才算出发地;语气词、犹豫、补充说明都不算。
_PLACE_LIKE = re.compile(r"^[一-龥A-Za-z0-9]{1,20}$")
_FILLER = re.compile(r"呃|嗯|那个|这个|回头|再说|不知道|说不好|忘了|可能|大概|反正|就是|然后|待定|再说吧")


def _strip_tokens(text: str, pattern) -> str:
    return re.sub(r"\s+", " ", pattern.sub(" ", str(text or ""))).strip(" ，,。；;的")


def intake_auto_enabled() -> bool:
    """是否自动进入出行澄清问卷(env 开关,默认开)。"""
    import os
    return os.environ.get("TRAVEL_INTAKE_AUTO", "true").strip().lower() in ("1", "true", "yes", "on")


def is_skip_message(text: str) -> bool:
    return bool(_SKIP_PATTERN.search(text or ""))


def is_unknown_answer(text: str) -> bool:
    return bool(_UNKNOWN_PATTERN.search(text or ""))


def is_intake_question(text: str) -> bool:
    """反问句和解释性输入不是槽位答案。"""
    return bool(_QUESTION_CUES.search(text or ""))


def _today():
    return datetime.now(timezone(timedelta(hours=8))).date()


def _city_label(request):
    city = (request or {}).get('city') or ''
    if city:
        return str(city)
    destination = (request or {}).get('destination') or ''
    normalized, _ = normalize_city(destination)
    return str(normalized or destination or '目的地')


def is_trip_request(request, text='') -> bool:
    """城市目的地 + 没有导航语 = 一次行程;具体地点 = 导航,不进问卷。"""
    request = request or {}
    if request.get('kind') == 'itinerary':
        # 指定景点的行程由 scenic 到达规划单独处理,不走本次问卷。
        return not _scenic_destination(request)
    if request.get('kind') != 'route':
        return False
    normalized, _ = normalize_city(request.get('destination'))
    if not normalized:
        return False
    if not request.get('origin'):
        return True
    return bool(_TRIP_WORDS.search(str(text or '')))


def _scenic_destination(request) -> bool:
    """行程目的地是具体景点(而非城市)时,交给 scenic 到达规划,不做行程问卷。"""
    destination = (request or {}).get('destination') or ''
    if not destination:
        return False
    normalized, _ = normalize_city(destination)
    return not normalized


def compute_queue(request, *, collected=None, max_questions=MAX_QUESTIONS):
    """按优先级返回还缺哪些槽位(空列表 = 直接出方案)。"""
    collected = collected or {}
    request = request or {}
    queue = []
    for field, _question, _example, _kind in TRAVEL_INTAKE_FIELDS:
        if field in collected:
            continue
        if field == 'days' and request.get('days'):
            continue
        if field == 'trip_date' and request.get('trip_date'):
            continue
        if field == 'origin' and request.get('origin'):
            continue
        if field == 'lodging' and (request.get('accommodation_request') or request.get('trip_scope')):
            continue
        queue.append(field)
    return queue[:max_questions]


def ask_question(field: str, request=None, *, remaining=0) -> str:
    """把槽位转成带示例的单条问题。

    序号按**槽位在规格中的位置**固定(天数=1、日期=2、出发地=3、住宿=4),
    不再按剩余槽位数算 —— 否则同一道题会显示不同编号。
    """
    spec = TRAVEL_SLOTS.get(field)
    if spec is None:
        return ""
    city = _city_label(request)
    question = spec.question
    if field == "lodging" and not (request or {}).get("days"):
        question = "这趟当天往返，还是要住宿？{city}住哪个片区，还是要我帮你挑几个候选？"
    text = question.format(city=city) if '{city}' in question else question
    tail = f"（例如 {spec.example}）" if spec.example else ""
    if spec.ordinal:
        tail += f"；这是第 {spec.ordinal} 个问题"
    return text + tail


def starts_another_trip(text: str, request_state=None) -> bool:
    """这一句是不是换目的地/要别的路线 —— 属于新的一趟行程,不是问卷答案。

    问卷进行中用户改主意(「我要去上海」),这一轮不该被当成槽位答案,
    也不该被当成「没接住」;旧问卷作废,新一趟按正常流程走。
    """
    if not re.search(r'我要去|我想去|想去|换去|改成去|怎么走|如何去|导航', str(text or '')):
        return False
    try:
        from .request import parse_travel_request
        request = parse_travel_request(text)
    except Exception:
        return False
    destination = str(getattr(request, 'destination', '') or '')
    if not destination:
        return False
    request_state = request_state or {}
    current = str(request_state.get('city') or request_state.get('destination') or '')
    if not current:
        return False
    return destination != current and not destination.startswith(current)


def slot_ordinal(field: str) -> int:
    """槽位在规格中的序号(天数=1、日期=2、出发地=3、住宿=4);未知则 0。"""
    spec = TRAVEL_SLOTS.get(field)
    return int(spec.ordinal) if spec is not None else 0


def disambiguation_question(field: str, request=None) -> str:
    """没接住时给具体候选,而不是把原题重发一遍。

    保留「（例如 …）」与固定序号:既让用户看到能答的形式,
    也让下游能认出这是一道问卷问题(记忆巩固据此跳过本轮答案)。
    """
    spec = TRAVEL_SLOTS.get(field)
    if spec is None:
        return ask_question(field, request)
    city = _city_label(request)
    question = spec.question
    if field == 'lodging' and not (request or {}).get('days'):
        question = "这趟当天往返，还是要住宿？{city}住哪个片区，还是要我帮你挑几个候选？"
    text = question.format(city=city) if '{city}' in question else question
    tail = f"（例如 {spec.example}）" if spec.example else ""
    if spec.ordinal:
        tail += f"；这是第 {spec.ordinal} 个问题"
    if not spec.options:
        return text + tail
    return (f"{text}{tail}\n选一个就行：{' / '.join(spec.options)}"
            "（也可以回「跳过」，我按默认假设出方案）")


def parse_date(text: str):
    """把口语日期解析成 ISO 日期;解析不出返回 None。"""
    text = str(text or '')
    today = _today()
    relative = {'今天': 0, '今日': 0, '今晚': 0, '明天': 1, '明日': 1, '明早': 1,
                '后天': 2, '大后天': 3}
    for token, offset in relative.items():
        if token in text:
            return (today + timedelta(days=offset)).isoformat()
    # 「三天后」「2天以后」是日期,不是行程天数。
    later = re.search(r"([0-9一二两三四五六七八九十]+)\s*(?:天|日)(?:后|以后)", text)
    if later:
        offset = _number(later.group(1))
        if offset and 1 <= offset <= 90:
            return (today + timedelta(days=offset)).isoformat()
    explicit = re.search(r"(?<!\d)(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})日?", text)
    if explicit:
        try:
            return date(int(explicit.group(1)), int(explicit.group(2)), int(explicit.group(3))).isoformat()
        except ValueError:
            return None
    month_day = re.search(r"(?<!\d)(\d{1,2})月(\d{1,2})[日号]", text)
    if month_day:
        try:
            candidate = date(today.year, int(month_day.group(1)), int(month_day.group(2)))
        except ValueError:
            return None
        if candidate < today:
            candidate = candidate.replace(year=today.year + 1)
        return candidate.isoformat()
    weekday = re.search(r"(下周|下星期|本周|这周|这星期|周|星期)([一二三四五六日天])", text)
    if weekday:
        prefix, token = weekday.group(1), weekday.group(2)
        target = _WEEKDAY.get(token)
        if target is None:
            return None
        current = today.weekday()
        if prefix.startswith('下'):
            days = (7 - current) + target
            days += 7 if days < 7 else 0
            days = 7 + ((target - current) % 7)
        elif prefix in ('本周', '这周', '这星期'):
            days = (target - current) % 7
        else:
            days = (target - current) % 7 or 7
        return (today + timedelta(days=days)).isoformat()
    if '周末' in text:
        ahead = (5 - today.weekday()) % 7
        return (today + timedelta(days=ahead or 7)).isoformat()
    return None


def _number(text):
    match = re.search(r"(\d+)", text or "")
    if match:
        return int(match.group(1))
    text = str(text or '')
    if '十' in text:
        # 复合中文数字:二十 → 20、十五 → 15、十 → 10
        head, _, tail = text.partition('十')
        tens = _CN_NUM.get(head, 1) if head else 1
        ones = _CN_NUM.get(tail, 0) if tail else 0
        return tens * 10 + ones
    for token, value in _CN_NUM.items():
        if token in text:
            return value
    return None


def parse_origin(text: str):
    """解析出发地;返回 (origin, origin_kind) 或 None。"""
    text = str(text or '').strip()
    if not text:
        return None
    if any(word in text for word in _CURRENT_WORDS):
        return '当前位置', 'current'
    if any(word in text for word in _HOME_WORDS) and len(text) <= 8:
        return '家', 'home'
    residual = _strip_tokens(text, _DATE_TOKENS)
    residual = _strip_tokens(residual, _LODGING_TOKENS)
    clause = _ORIGIN_CLAUSE.search(residual)
    if clause and clause.group(1).strip():
        # 「从…出发/坐…」是明确的出发地说法,优先采信从句本身。
        candidate = clause.group(1)
        if _ORIGIN_BLOCK.search(candidate):
            return None
    else:
        if not residual or _ORIGIN_BLOCK.search(residual):
            return None
        candidate = residual
    candidate = re.sub(r"^(?:我|我们|从|在|出发地|起点)+", "", candidate)
    candidate = re.sub(r"(?:出发|启程|起点|出发地)+$", "", candidate)
    candidate = _clean_place(candidate)
    if not candidate or len(candidate) > 30:
        return None
    if candidate in ('我', '我们', '这里', '那', '出发地', '起点'):
        return None
    if re.fullmatch(r'[0-9.．\s]+', candidate):
        # 纯数字不是地点:「1」是天数,不是出发地(2026-11-20 线上会话)。
        return None
    if not _PLACE_LIKE.fullmatch(candidate) or _FILLER.search(candidate):
        return None
    return candidate, 'place'


def _lodging_segment(text: str) -> str:
    """只取带住宿线索的那一段,别把整句话当成片区。

    「后天从北京南站出发去南京玩两天,住新街口附近」里的片区是「新街口附近」,
    不是前半句 —— 不切段的话,出发地从句会被当成住宿区域写进方案。
    """
    for part in re.split(r"[，,。；;、\n]", str(text or '')):
        if re.search(r"住宿|住在|住|酒店|民宿|宾馆|旅馆", part):
            return part
    return str(text or '')


def parse_lodging(text: str, *, allow_area=False):
    """解析住宿槽位;返回 (trip_scope, accommodation_request) 或 None。

    allow_area 只在用户正在回答住宿问题时才把自由文本当作片区,
    否则「北京南站」这种回答会被误当成住宿区域。
    """
    text = str(text or '').strip()
    if not text:
        return None
    scope = None
    request = None
    if any(word in text for word in _ROUND_TRIP_WORDS):
        scope = 'round_trip'
    elif any(word in text for word in _OVERNIGHT_WORDS):
        scope = 'overnight'
    if any(word in text for word in _RECOMMEND_WORDS):
        request = 'recommend'
    elif scope is None and request is None:
        has_cue = bool(re.search(r"住宿|住|酒店|民宿|宾馆|旅馆|过夜|往返", text))
        if allow_area or has_cue:
            area = _clean_place(re.sub(r"(?:住宿|住在|住在哪|住|酒店|民宿|宾馆|旅馆)", " ",
                                       _lodging_segment(text)))
            area = re.sub(r"^(?:我|我们)", "", area or '').strip()
            if (area and len(area) <= 20 and area not in ('我', '我们')
                    and not _FILLER.search(area)
                    and not re.search(r"从|出发|去|到|玩|坐|车|票|好|订", area)):
                request = area
    if scope is None and request is None:
        return None
    return scope, request


# ---------------------------------------------------------------------------
# 声明式槽位规格(规则见 agent/slots.py)
#   * 带线索的值落对应槽位;裸值只落当前正在问的槽位;
#   * 类型/取值域不合规的值不写;
#   * 问题里出现的例子必须在接受词汇表里 —— 问题承诺的,解析器兑现。
# ---------------------------------------------------------------------------
_DAYS_CUE = re.compile(r"(?<![第几])[0-9一二两三四五六七八九十]+\s*(?:天|日|晚)(?!后|以后)")
_BARE_DAYS = re.compile(r"\s*([0-9一二两三四五六七八九十]{1,3})\s*(?:天|日|晚)?[。!！\s]*")
_ORIGIN_CUE = re.compile(r"出发地|起点|从|当前位置|现在位置|我的位置|我这里|此处|这里|我家|家里|家在")
_LODGING_CUE = re.compile(r"住宿|住|过夜|不过夜|往返|当天回|当日返回|不住宿|早出晚归|酒店|民宿|宾馆|旅馆|候选|推荐|挑|选")
# 用户把问题原话压缩成自己的说法(「你帮我候选」);这类说法也要认。
_EXTENDED_RECOMMEND = re.compile(r"候选|你帮我|帮我(?:挑|选|找|定|推荐|安排)|"
                                 r"你(?:挑|选|定|安排|推荐|决定)|随便|都行")


def _parse_days_slot(text: str, *, current: bool = False, request=None):
    """天数:「2天」「两天」都认;裸数字只在问这一项时认。"""
    t = str(text or '').strip()
    match = re.search(r"([0-9一二两三四五六七八九十]+)\s*(?:天|日|晚)(?!后|以后)", t)
    if not match and current:
        match = _BARE_DAYS.fullmatch(t)
    if not match:
        return None
    value = _number(match.group(1))
    if value is None or not (1 <= value <= 90):
        return None
    return {'days': value}


def _parse_date_slot(text: str, *, current: bool = False, request=None):
    parsed = parse_date(text)
    if not parsed:
        return None
    return {'trip_date': parsed}


def _parse_origin_slot(text: str, *, current: bool = False, request=None):
    parsed = parse_origin(text)
    if not parsed:
        return None
    origin, kind = parsed
    if kind == 'place' and not re.search(r'[一-龥A-Za-z]', str(origin or '')):
        return None
    return {'origin': origin, 'origin_kind': kind}


def _parse_lodging_slot(text: str, *, current: bool = False, request=None):
    t = str(text or '').strip()
    if _EXTENDED_RECOMMEND.search(t):
        return {'accommodation_request': 'recommend'}
    parsed = parse_lodging(t, allow_area=current)
    if not parsed:
        return None
    scope, accommodation = parsed
    bucket = {}
    if scope:
        bucket['trip_scope'] = scope
    if accommodation:
        bucket['accommodation_request'] = accommodation
    return bucket or None


def _days_value(value) -> bool:
    """取值域校验:1~90 的整数天(解析器给出的是 {'days': n} 桶,校验器两种都收)。"""
    if isinstance(value, dict):
        value = value.get('days')
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 90


def _travel_spec(field: str, example: str, kind: str, *, cue=None, parse=None,
                 validate=None, accepted=(), options=()) -> SlotSpec:
    question = dict((f, q) for f, q, _e, _k in TRAVEL_INTAKE_FIELDS)[field]
    ordinal = [f for f, _q, _e, _k in TRAVEL_INTAKE_FIELDS].index(field) + 1
    return SlotSpec(field=field, question=question, kind=kind, example=example,
                    accepted=tuple(accepted), options=tuple(options), cue=cue,
                    parse=parse, validate=validate, ordinal=ordinal)


TRAVEL_SLOTS = SlotRegistry('travel')
TRAVEL_SLOTS.register(_travel_spec(
    'days', '2 或 2天', 'count', cue=_DAYS_CUE, parse=_parse_days_slot,
    validate=_days_value,
    accepted=('2', '2天', '两天'), options=('1 天', '2 天', '3 天')))
TRAVEL_SLOTS.register(_travel_spec(
    'trip_date', '11月22日', 'date', cue=_DATE_TOKENS, parse=_parse_date_slot,
    accepted=('明天', '后天', '11月22日'), options=('今天', '明天', '后天')))
TRAVEL_SLOTS.register(_travel_spec(
    'origin', '北京南站', 'place', cue=_ORIGIN_CUE, parse=_parse_origin_slot,
    accepted=('北京南站', '当前位置', '我家'),
    options=('当前位置', '我家', '北京南站')))
TRAVEL_SLOTS.register(_travel_spec(
    'lodging', '住新街口附近', 'choice', cue=_LODGING_CUE, parse=_parse_lodging_slot,
    accepted=('住新街口附近', '当天往返', '你帮我挑几个候选'),
    options=('当天往返', '住新街口附近', '你帮我挑几个候选')))


def parse_answer(text: str, fields=None, request=None, *, current=None):
    """从一句回答里解析出所有命中的槽位;解析不出的槽位不写入。

    一句话可以同时回答多个槽位(「后天下午从北京南站出发,待2天,住新街口」),
    所以按顺序逐个剥离已识别的片段,避免后一个槽位读到前一个槽位的词。
    """
    text = str(text or '').strip()
    if not text or is_skip_message(text):
        return {}
    specs = [spec for spec in TRAVEL_SLOTS.specs() if not fields or spec.field in fields]
    slot_values = parse_slots(text, specs, current=current, request=request,
                               skip_check=is_skip_message)
    merged = {}
    for bucket in slot_values.values():
        if isinstance(bucket, dict):
            merged.update(bucket)
    return merged


_ORIGIN_CLAUSE = re.compile(r"从\s*([^，,。；;]{1,30}?)\s*(?:出发|启程|坐|乘|到|去|前往|$)")


def harvest_slots(text, request=None):
    """从用户第一句话里捡已经说清楚的条件(日期/出发地/住宿),不用再问一遍。

    只认明确说过的:日期用「后天/周五/11月22日」,出发地要有「从…出发/坐」从句,
    住宿要有「住/住宿/过夜/往返」线索。捡不到就不捡 —— 宁可多问一句,
    也不把目的地当成出发地。
    """
    text = str(text or '').strip()
    values = {}
    if not text:
        return values
    parsed_date = parse_date(text)
    if parsed_date:
        values['trip_date'] = parsed_date
    lodging = parse_lodging(text)
    if lodging:
        scope, accommodation = lodging
        if scope:
            values['trip_scope'] = scope
        if accommodation:
            values['accommodation_request'] = accommodation
    match = _ORIGIN_CLAUSE.search(text)
    if match:
        candidate = _clean_place(match.group(1))
        destination = city_of(request or {})
        if (candidate and len(candidate) <= 30 and candidate != destination
                and _PLACE_LIKE.fullmatch(candidate) and not _FILLER.search(candidate)):
            values['origin'] = candidate
            values['origin_kind'] = 'place'
    return values


def has_plan(task, request=None):
    """这趟是否已经出过方案(有建议/日程/地图证据)。

    已经出过方案就不再重新开问卷:否则同一段对话里每一轮都会重新追问,
    把用户问烦。用户在方案基础上改条件走「更新」路径,不靠问卷。
    换了目的地(城市不同)算新的一趟,旧方案不作数。
    """
    model = ((task or {}).get('itinerary') or {})
    planned = bool(model.get('proposal') or model.get('day_suggestions') or model.get('journey'))
    if not planned:
        return False
    current_city = city_of(request or {})
    planned_city = model.get('base_city') or ''
    if current_city and planned_city and current_city != planned_city:
        return False
    return True


def bucket_values(values):
    """把解析结果按问卷槽位分桶;住宿类字段合并到一个 lodging 桶。"""
    values = values or {}
    buckets = {}
    if 'days' in values:
        buckets['days'] = {'days': values['days']}
    if 'trip_date' in values:
        buckets['trip_date'] = {'trip_date': values['trip_date']}
    if 'origin' in values:
        buckets['origin'] = {'origin': values['origin'],
                             'origin_kind': values.get('origin_kind', 'place')}
    lodging = {}
    if 'trip_scope' in values:
        lodging['trip_scope'] = values['trip_scope']
    if 'accommodation_request' in values:
        lodging['accommodation_request'] = values['accommodation_request']
    if lodging:
        buckets['lodging'] = lodging
    return buckets


def city_of(request):
    city = (request or {}).get('city') or ''
    if city:
        return str(city)
    normalized, _ = normalize_city((request or {}).get('destination'))
    return str(normalized or '')


def ensure_itinerary_model(task, *, city=None, days=None):
    """把「去某城市」的导航型请求升级成行程模型(不重建已有日程)。"""
    task = deepcopy(task)
    model = task.get('itinerary')
    if not isinstance(model, dict) or not model:
        model = {'schema_version': 1, 'origin': None, 'origin_kind': 'missing',
                 'duration_days': None, 'base_city': None, 'destination_place': None,
                 'day_stops': {}, 'patches': [], 'day_suggestions': {},
                 'evidence': {}, 'invalidated_days': []}
        task['itinerary'] = model
        task['task_kind'] = 'itinerary'
    if city:
        model['base_city'] = city
        model.setdefault('evidence', {})['base_city'] = 'user_request'
    if days:
        model['duration_days'] = days
        model.setdefault('evidence', {})['duration_days'] = 'user_request'
    return task


def _validated_values(values):
    """写回前的最后一道闸:类型/取值域不合规的槽位一律不写、不标 provided。

    「1」当出发地被写进来过一次(2026-11-20 线上会话),根因就是这里没有校验。
    """
    out = {}
    for key, value in (values or {}).items():
        if key == 'days':
            if isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 90:
                out[key] = value
            continue
        if key == 'origin':
            origin = str(value or '').strip()
            if origin and re.search(r'[一-龥A-Za-z]', origin):
                out[key] = origin
                kind = (values or {}).get('origin_kind')
                if kind in ('place', 'current', 'home'):
                    out['origin_kind'] = kind
            continue
        if key == 'trip_date':
            if re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(value or '')):
                out[key] = value
            continue
        out[key] = value
    return out


def apply_values(task, values, *, request=None, source='user_request'):
    """把解析出的槽位写回任务信封(会话内数据,不是永久画像)。

    source='assumption' 表示这是兜底假设(用户跳过澄清时填的默认值),
    它会进方案但不进 confirmed_summary —— 不能当成用户确认过的事实。
    """
    task = deepcopy(task)
    values = _validated_values(values)
    if not values:
        return task
    request_state = task.get('request_state')
    if not isinstance(request_state, dict) or request_state.get('schema_version') != 1:
        request_state = {'schema_version': 1}
    request_state.setdefault('sources', {})
    city = city_of(request)
    if 'days' in values:
        request_state['days'] = values['days']
        request_state['sources']['days'] = {'source': source, 'status': 'provided'}
    if 'trip_date' in values:
        request_state['trip_date'] = values['trip_date']
        request_state['sources']['trip_date'] = {'source': source, 'status': 'provided'}
    if 'origin' in values:
        request_state['origin'] = values['origin']
        request_state['origin_kind'] = values.get('origin_kind', 'place')
        request_state['sources']['origin'] = {'source': source, 'status': 'provided'}
    if 'trip_scope' in values:
        request_state['trip_scope'] = values['trip_scope']
        request_state['sources']['trip_scope'] = {'source': source, 'status': 'provided'}
    if 'accommodation_request' in values:
        request_state['accommodation_request'] = values['accommodation_request']
        request_state['sources']['accommodation_request'] = {'source': source, 'status': 'provided'}
    if city and not request_state.get('city'):
        request_state['city'] = city
    task['request_state'] = request_state
    if request_state.get('kind') != 'itinerary' and city:
        request_state['kind'] = 'itinerary'
        request_state['destination'] = request_state.get('destination') or city
        task = ensure_itinerary_model(task, city=city,
                                      days=request_state.get('days') or values.get('days'))
    model = task.get('itinerary')
    if isinstance(model, dict) and model:
        if 'days' in values:
            model['duration_days'] = values['days']
            model.setdefault('evidence', {})['duration_days'] = source
        if 'origin' in values:
            model['origin'] = values['origin']
            model['origin_kind'] = values.get('origin_kind', 'place')
            model.setdefault('evidence', {})['origin'] = source
        if 'trip_date' in values:
            model['trip_date'] = values['trip_date']
        if 'trip_scope' in values:
            model['trip_scope'] = values['trip_scope']
        if 'accommodation_request' in values:
            model['accommodation_request'] = values['accommodation_request']
    return task


def _confirmed_slot(request_state, key) -> bool:
    """该槽位是否由用户明确说过(兜底假设不算)。"""
    sources = request_state.get('sources') or {}
    entry = sources.get(key)
    if isinstance(entry, dict):
        return entry.get('source') in ('user_request', 'user_update')
    return False


def confirmed_summary(task_or_request):
    """把已确认的出行条件渲染成一句可读文本(只列用户真的说过的)。"""
    source = task_or_request or {}
    request_state = source.get('request_state') if isinstance(source.get('request_state'), dict) else source
    parts = []
    city = request_state.get('city') or ''
    if request_state.get('days') and _confirmed_slot(request_state, 'days'):
        parts.append(f"{city or '目的地'}{request_state['days']}天" if city else f"{request_state['days']}天")
    if request_state.get('trip_date') and _confirmed_slot(request_state, 'trip_date'):
        parts.append('出发日期 ' + str(request_state['trip_date']))
    if request_state.get('origin') and _confirmed_slot(request_state, 'origin'):
        parts.append('出发地 ' + str(request_state['origin']))
    scope = request_state.get('trip_scope')
    if scope == 'round_trip' and _confirmed_slot(request_state, 'trip_scope'):
        parts.append('当天往返')
    elif scope == 'overnight' and _confirmed_slot(request_state, 'trip_scope'):
        parts.append('过夜住宿')
    accommodation = request_state.get('accommodation_request')
    if accommodation and accommodation != 'recommend' and _confirmed_slot(request_state, 'accommodation_request'):
        parts.append('住宿 ' + str(accommodation))
    elif accommodation == 'recommend' and _confirmed_slot(request_state, 'accommodation_request'):
        parts.append('住宿由我按低碳便利挑选候选')
    return '；'.join(parts)


__all__ = [
    "TRAVEL_INTAKE_FIELDS", "MAX_QUESTIONS", "MAX_INTAKE_ATTEMPTS",
    "intake_auto_enabled", "is_skip_message",
    "is_unknown_answer", "is_intake_question", "is_trip_request", "compute_queue",
    "ask_question", "disambiguation_question", "slot_ordinal", "starts_another_trip",
    "parse_date", "parse_origin",
    "parse_lodging", "parse_answer", "TRAVEL_SLOTS",
    "apply_values", "bucket_values", "ensure_itinerary_model", "confirmed_summary",
]
