"""节能补数问卷(P17) — 多轮一问一答,自动收集缺失的家庭用量参数。

当节能方案「卡在守卫」或「存在未量化行动」时,方案算不出「暂不估算金额/减排」。
本模块负责:
  - 计算还缺哪些字段(compute_intake_queue)
  - 把字段转成自然语言问题(ask_question)
  - 字段级解析用户的一句话答案(parse_field_answer,兜底裸值)

写回画像复用 personalization.remember_confirmed;对话状态复用 routing.Demand 的 state dict
(键名 energy_intake,由 core._chat_enhanced_impl 编排)。
"""
from __future__ import annotations

import os
import re
from typing import Optional

from agent.slots import SlotRegistry, SlotSpec
from user_profile.quantities import has_water_price_unit, parse_monthly_bill, parse_water_price

# (field, question, example, kind) 顺序即提问顺序:硬阻断优先,量化增益次之。
INTAKE_FIELDS = (
    ("family_size", "家里一共几口人？", "3口人", "blocker"),
    ("appliances", "你家正在使用哪些电器？", "空调、冰箱、电热水器、洗衣机", "blocker"),
    ("monthly_electricity_bill", "每月电费大概多少元？", "200元", "basis"),
    ("city", "你在哪个城市？不同城市电价不同", "北京", "basis"),
    ("home_size_sqm", "房子大概多少平米？", "90平", "quantify"),
    ("ac_temp_setting", "夏天空调一般开多少度？", "26度", "quantify"),
    ("uses_gas", "家里用燃气吗（燃气灶/燃气热水器）？", "用 / 不用", "quantify"),
    ("shower_minutes", "每次淋浴大概几分钟？", "10分钟", "quantify"),
    ("shower_flow_lpm", "花洒大概每分钟出多少升水？不确定可答“不知道”", "8升/分钟", "quantify"),
    ("showers_per_person_week", "每人每周大概洗几次澡？", "7次", "quantify"),
    ("water_price_per_m3", "当地水价大概多少一吨？", "5元", "quantify"),
)

# 中文数字 → 阿拉伯(家庭人数)
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

# 跳过口令:用户可在任意一步说「跳过/够了/直接使用/按现有信息使用方案」提前出方案
_SKIP_PATTERN = re.compile(
    r"(?:跳过|算了|先出方案|直接(?:按现有信息)?(?:给|出|使用|用)(?:这份|当前|现有)?(?:家庭节能|节能)?(?:方案|计划|草案)?"
    r"|按现有(?:信息|条件|资料)(?:直接)?(?:使用|用|出方案|来)?(?:这份|当前)?(?:家庭节能|节能)?(?:方案|计划|草案)?"
    r"|(?:先)?(?:不补充|不用补充|暂停补充)(?:精算信息|家庭信息|信息)?(?:了)?"
    r"|先(?:用|按)(?:现有|当前|这份)(?:信息|方案|计划|草案)"
    r"|出方案吧|够了|可以了|不用问了|别问了)"
)

# "这题我答不了"口令:只跳过**当前这一项**,继续问后面的。
# 花洒流量、每月用气量这类参数很多人确实不知道,不能把人卡在同一题上(2026-10 内测)。
_UNKNOWN_PATTERN = re.compile(r"(?:不知道|不清楚|不了解|不确定|没量过|没测过|没看过|说不好|记不清|忘了)")


def intake_auto_enabled() -> bool:
    """是否自动进入补数问卷(env 开关,默认开)。"""
    return os.environ.get("ENERGY_INTAKE_AUTO", "true").strip().lower() in ("1", "true", "yes", "on")


def is_skip_message(text: str) -> bool:
    return bool(_SKIP_PATTERN.search(text or ""))


def is_unknown_answer(text: str) -> bool:
    """用户是否明确表示"这题我答不了"(与"整份问卷都别问了"的跳过不同)。"""
    return bool(_UNKNOWN_PATTERN.search(text or ""))


def ask_question(field: str) -> str:
    """把字段转成带示例的单条问题。"""
    for f, q, example, _kind in INTAKE_FIELDS:
        if f == field:
            return f"{q}（例如 {example}）"
    return f"请补充{field}。"


def _city_known(city: str) -> bool:
    from .policies import lookup_city_pricing
    cleaned = (city or "").strip()
    return bool(cleaned) and (cleaned == "default" or lookup_city_pricing(cleaned) is not None)


def compute_intake_queue(profile) -> list:
    """按优先级返回还缺哪些字段(空列表 = 无需补数)。

    profile 为 HouseholdProfile(resolve_profile 之后)。缺值语义:None / 空串 / 空列表。
    用户已明确答过"不知道"的字段(profile.declined_intake_fields)不再出队。
    """
    bills = ("monthly_electricity_bill", "monthly_water_bill", "monthly_gas_bill")
    has_bill = any((getattr(profile, k) or 0) > 0 for k in bills)
    city = getattr(profile, "city", "") or ""
    city_known = _city_known(city)
    has_ac = any(
        "空调" in str(a or "") or str(a or "").strip().lower() in ("ac", "air_conditioner", "air conditioner")
        for a in (profile.appliances or [])
    )
    declined = set(getattr(profile, "declined_intake_fields", None) or [])
    answer_states = getattr(profile, "intake_answers", None) or {}
    queue = []
    if profile.family_size is None:
        queue.append("family_size")
    if not profile.appliances:
        queue.append("appliances")
    if not has_bill:
        queue.append("monthly_electricity_bill")
    if not city_known:
        queue.append("city")
    if profile.home_size_sqm is None:
        queue.append("home_size_sqm")
    if profile.ac_temp_setting is None and has_ac:
        queue.append("ac_temp_setting")
    if profile.uses_gas is None:
        queue.append("uses_gas")
    if profile.shower_minutes is None:
        queue.append("shower_minutes")
    if profile.shower_flow_lpm is None:
        queue.append("shower_flow_lpm")
    if profile.showers_per_person_week is None:
        queue.append("showers_per_person_week")
    if profile.water_price_per_m3 is None:
        queue.append("water_price_per_m3")
    # Explicitly declining a question applies across sessions. Missing facts
    # remain missing; the planner may still explain why a precise value is absent.
    queue = [f for f in queue if (answer_states.get(f) or {}).get('status') not in ('unknown', 'skipped')]
    if not declined:
        return queue
    # 用户答过"不知道"的项不再重复追问。blocker 类(人数/电器)除外 ——
    # 它们决定方案能不能生成,必须问到自己答或说"跳过"。
    blockers = {f for f, _q, _e, kind in INTAKE_FIELDS if kind == "blocker"}
    return [f for f in queue if f not in declined or f in blockers]


def _first_number(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:\.\d+)?)", text or "")
    return float(m.group(1)) if m else None


def _cn_or_arabic(text: str) -> Optional[int]:
    m = re.search(r"([一二三四五六七八九十两]|\d+)", text or "")
    if not m:
        return None
    tok = m.group(1)
    if tok in _CN_NUM:
        return _CN_NUM[tok]
    try:
        return int(tok)
    except ValueError:
        return None


def parse_field_answer(field: str, text: str):
    """字段级解析用户的一句话答案(兜底裸值)。解析不出返回 None。

    多轮问答里每轮只针对一个字段,所以这里比整句 _parse_household_hints 更敢下结论。
    """
    t = (text or "").strip()
    if not t or is_skip_message(t):
        return None
    if field == "family_size":
        n = _cn_or_arabic(t)
        return n if n and 1 <= n <= 20 else None
    if field == "home_size_sqm":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:平|平米|平方米|㎡)", t) or re.fullmatch(r"(\d+(?:\.\d+)?)", t)
        if m:
            v = float(m.group(1))
            return v if 10 <= v <= 2000 else None
        return None
    if field in ("monthly_electricity_bill", "monthly_water_bill", "monthly_gas_bill", "water_price_per_m3"):
        v = _first_number(t)
        if v is None:
            return None
        if field == "water_price_per_m3":
            return v if 0 < v <= 100 else None
        return v if 0 <= v <= 5000 else None
    if field == "ac_temp_setting":
        m = re.search(r"(\d{2})\s*度", t) or re.fullmatch(r"(\d{2})", t)
        if m:
            v = int(m.group(1))
            return v if 16 <= v <= 32 else None
        return None
    if field == "shower_minutes":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:分|分钟)", t) or re.fullmatch(r"(\d+(?:\.\d+)?)", t)
        if m:
            v = float(m.group(1))
            return v if 0 < v <= 120 else None
        return None
    if field == "shower_flow_lpm":
        # 用户多半不知道流量:认「不知道/不清楚」并返回 None,
        # 由 core 的 is_unknown_answer 分支跳过这一项,而不是反复追问。
        if is_unknown_answer(t) or "没有量" in t:
            return None
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:升|L|l|升/分钟)?", t)
        if m:
            v = float(m.group(1))
            return v if 0 < v <= 50 else None
        return None
    if field == "showers_per_person_week":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:次|回)", t) or re.fullmatch(r"(\d+(?:\.\d+)?)", t)
        if m:
            v = float(m.group(1))
            return v if 0 <= v <= 21 else None
        return None
    if field == "uses_gas":
        if re.search(r"不用|没有|不烧|否|无", t):
            return False
        if re.search(r"用|有|是|对|烧|燃气灶|燃气热水器", t):
            return True
        return None
    if field == "city":
        from .policies import CITY_TIER_PRICING
        t_lower = t.lower()
        for key, pricing in CITY_TIER_PRICING.items():
            if key == "default":
                continue
            for alias in pricing.city_aliases:
                if alias and alias.lower() in t_lower:
                    return key
        return None
    # appliances 由 _parse_household_hints 处理,这里不强解析
    return None


# 唯一一份问句探测器在 agent/slots.py(出行/节能共用),这里保留别名。
from agent.slots import QUESTION_CUES as _QUESTION_CUES
_NONFACT_CUES = re.compile(r"假如|假设|如果|比如|例如|建议|应该")
_NUMBER = r"\d+(?:\.\d+)?"
_COUNT = r"(?:\d+|[一二三四五六七八九十两])"
_BARE_VALUES = {
    'family_size': _COUNT + r"\s*(?:口人|个人|人|口)?",
    'home_size_sqm': _NUMBER + r"\s*(?:平方米|平米|平|㎡)?",
    'monthly_electricity_bill': _NUMBER + r"\s*(?:元|块钱|块)?",
    'monthly_water_bill': _NUMBER + r"\s*(?:元|块钱|块)?",
    'monthly_gas_bill': _NUMBER + r"\s*(?:元|块钱|块)?",
    'water_price_per_m3': _NUMBER + r"\s*(?:元|块)?(?:\s*(?:每吨|一吨|/吨|/立方米|每立方米))?",
    'ac_temp_setting': _NUMBER + r"\s*(?:度|℃)?",
    'shower_minutes': _NUMBER + r"\s*(?:分钟|分)?",
    'shower_flow_lpm': r"(?:每分钟\s*)?" + _NUMBER + r"\s*(?:升|[lL])?(?:\s*(?:/|每)\s*(?:分钟|分|min))?",
    'showers_per_person_week': _NUMBER + r"\s*(?:次|回)?",
}
_FIELD_CUES = {
    'family_size': r"家庭人数|人数|家里|我家|家中|一共|总共",
    'home_size_sqm': r"住房面积|房屋面积|面积|房子|住房",
    'monthly_electricity_bill': r"电费", 'monthly_water_bill': r"水费",
    'monthly_gas_bill': r"燃气费|煤气费", 'water_price_per_m3': r"水价|每吨|每立方米|每方|元/吨|元/立方米|元/方",
    'ac_temp_setting': r"空调|设定温度", 'shower_minutes': r"淋浴|洗澡|冲凉",
    'shower_flow_lpm': r"花洒|淋浴流量|流量|出水量",
    'showers_per_person_week': r"每周|一周|礼拜|每人每周",
    'uses_gas': r"燃气|煤气", 'appliances': r"电器|家电", 'city': r"城市|住在|家在",
}
_UNIT_VALUES = {
    'family_size': _COUNT + r"\s*(?:口人|个人|人|口)",
    'home_size_sqm': _NUMBER + r"\s*(?:平方米|平米|平|㎡)",
    'monthly_electricity_bill': _NUMBER + r"\s*(?:元|块钱|块)",
    'monthly_water_bill': _NUMBER + r"\s*(?:元|块钱|块)",
    'monthly_gas_bill': _NUMBER + r"\s*(?:元|块钱|块)",
    'water_price_per_m3': _NUMBER + r"\s*(?:元|块)(?:\s*(?:每吨|一吨|/吨|/立方米|每立方米))?",
    'ac_temp_setting': _NUMBER + r"\s*(?:度|℃)",
    'shower_minutes': _NUMBER + r"\s*(?:分钟|分)",
    'shower_flow_lpm': _NUMBER + r"\s*(?:升|[lL])(?:\s*(?:/|每)\s*(?:分钟|分|min))?",
    'showers_per_person_week': _NUMBER + r"\s*(?:次|回)",
}



# ---------------------------------------------------------------------------
# 声明式槽位规格(与出行共用 agent/slots.py 的语义)
#   * 问题文案、示例、序号、候选统一由规格发布;
#   * 没接住时给具体候选,而不是把原题重发一遍;
#   * 解析仍走本模块既有的 strict_intake_answer / parse_intake_patch
#     (带线索的值可落任何槽位、裸值只落当前槽位、类型与范围已校验),行为不变。
# ---------------------------------------------------------------------------
ENERGY_SLOT_OPTIONS = {
    'family_size': ('2 口人', '3 口人', '4 口人'),
    'appliances': ('空调、冰箱、电热水器', '只有空调和冰箱', '燃气灶和燃气热水器'),
    'monthly_electricity_bill': ('100 元', '200 元', '300 元'),
    'city': ('北京', '上海', '广州'),
    'home_size_sqm': ('60 平', '90 平', '120 平'),
    'ac_temp_setting': ('24 度', '26 度', '28 度'),
    'uses_gas': ('用', '不用'),
    'shower_minutes': ('5 分钟', '10 分钟', '15 分钟'),
    'shower_flow_lpm': ('6 升/分钟', '8 升/分钟', '10 升/分钟'),
    'showers_per_person_week': ('5 次', '7 次', '10 次'),
    'water_price_per_m3': ('3 元', '5 元', '8 元'),
}


def _energy_spec(field: str, example: str, kind: str) -> SlotSpec:
    question = dict((f, q) for f, q, _e, _k in INTAKE_FIELDS)[field]
    ordinal = [f for f, _q, _e, _k in INTAKE_FIELDS].index(field) + 1
    cue = _FIELD_CUES.get(field)
    return SlotSpec(field=field, question=question, kind=kind, example=example,
                    accepted=(example,), options=ENERGY_SLOT_OPTIONS.get(field, ()),
                    cue=re.compile(cue) if cue else None,
                    parse=(lambda text, *, current=False, request=None, _f=field:
                           strict_intake_answer(_f, text, (request or {}).get('hints'))),
                    ordinal=ordinal)


ENERGY_SLOTS = SlotRegistry('energy')
for _f, _q, _e, _k in INTAKE_FIELDS:
    ENERGY_SLOTS.register(_energy_spec(_f, _e, _k))


def energy_disambiguation_question(field: str) -> str:
    """没接住时给具体候选(而不是把原题重发一遍)。"""
    spec = ENERGY_SLOTS.get(field)
    question = ask_question(field)
    if spec is None or not spec.options:
        return question
    return (f"{question}\n选一个就行：{' / '.join(spec.options)}"
            "（也可以回「不知道」跳过这项，或回「够了」直接出方案。）")


def is_intake_question(text: str) -> bool:
    """Meta questions and numbered recommendations are never measured answers."""
    return bool(_QUESTION_CUES.search(text or '') or _NONFACT_CUES.search(text or ''))


def intake_reply_control(field: str, text: str):
    """Return skip/unknown only for a compatible response, never another field."""
    t = (text or '').strip()
    if not t or is_intake_question(t):
        return None
    if is_skip_message(t):
        return 'skip'
    if is_unknown_answer(t):
        mentioned = [name for name, cue in _FIELD_CUES.items() if re.search(cue, t)]
        if mentioned and field not in mentioned:
            return None
        return 'unknown'
    return None


def strict_intake_answer(field: str, text: str, hints=None):
    """Interpret only this slot's bare value or explicitly qualified clause.

    Broad parse_field_answer is retained for legacy independent callers. This
    boundary prevents a recommendation number or another field's number from
    being written as the currently requested measurement.
    """
    t = (text or '').strip()
    if not t or is_intake_question(t) or is_skip_message(t) or is_unknown_answer(t):
        return None
    hints = hints if isinstance(hints, dict) else {}
    if field == 'water_price_per_m3':
        return parse_water_price(t, allow_bare=True)
    if field in ('monthly_electricity_bill', 'monthly_water_bill', 'monthly_gas_bill'):
        return parse_monthly_bill(t, field, allow_bare=True)
    filler = r"(?:大约|大概|差不多|约|目前|一般|通常|是|为|有|一共|总共|流量|出水|每分钟|\s|：|:)*"
    suffix = r"(?:左右|上下|吧)?[。！!\s]*"
    if field in _BARE_VALUES:
        bare = _BARE_VALUES[field]
        # Match only numbers after this field's cue; never the first number in
        # an unrelated clause such as '我家4人，花洒每分钟8升'.
        for clause in re.split(r"[，,；;。\n]", t):
            cue = re.search(_FIELD_CUES[field], clause)
            if cue:
                tail = clause[cue.end():]
                match = re.search(r"(?<![\d.+\-一二三四五六七八九十两])" + _UNIT_VALUES[field], tail)
                if match:
                    return parse_field_answer(field, match.group(0))
                match = re.fullmatch(filler + '(' + bare + ')' + suffix, tail)
                if match:
                    return parse_field_answer(field, match.group(1))
        match = re.fullmatch(filler + '(' + bare + ')' + suffix, t)
        return parse_field_answer(field, match.group(1)) if match else None
    if field == 'uses_gas':
        if re.fullmatch(r"(?:我家|家里|家中)?(?:用|有|是|对|不用|没有|不烧|否|无)(?:燃气|煤气|燃气灶|燃气热水器)?[。！!\s]*", t):
            return parse_field_answer(field, t)
        return None
    if field == 'city':
        if re.fullmatch(r"(?:我家在|我住在|家在|住在|我在|所在城市是|城市是)?[A-Za-z\u4e00-\u9fff]{2,20}[。！!\s]*", t):
            return parse_field_answer(field, t)
        return None
    if field == 'appliances':
        devices = hints.get('appliances')
        if isinstance(devices, list) and devices:
            return devices
        known = ('燃气热水器', '电热水器', '热水器', '空调', '冰箱', '洗衣机',
                 '洗碗机', '燃气灶', '电饭煲', '烘干机', '电暖器', '电视', '灯')
        found = [name for name in known if name in t and not (name == '热水器' and any(n in t for n in ('燃气热水器', '电热水器')))]
        rest = t
        for name in known:
            rest = rest.replace(name, '')
        rest = re.sub(r"我家|家里|家中|目前|现在|正在|使用|电器|家电|有|是|为|的|[、和与及\s，,。：:]", '', rest)
        return found if found and not rest else None
    return None


def parse_intake_patch(text: str, current_field: str, hints=None) -> dict:
    """Accept all labelled answers in a reply, but a bare value only for its slot.

    Question wording supplies the period for a bare bill answer, not for a
    differently labelled bill. Third-party/historical/hypothetical clauses do
    not become household measurements merely because an intake is active.
    """
    from user_profile.domain_mining import extract_household_patch
    if re.search(r'假如|假设|如果|比如|例如|要是', text or ''):
        return {}
    patch = extract_household_patch(text)
    candidates = {field: [value] for field, value in patch.items()}
    hints = hints or {}
    blocked = re.compile(r'假如|假设|如果|比如|例如|朋友|同事|邻居|别人|他家|她家|以前|曾经|去年|前年|建议|应该|可能|也许|还是|或者|或是|或|负')
    foreign_context = False
    for clause in re.split(r'[，,；;。\n]', text or ''):
        if re.search(r'朋友|同事|邻居|别人|他家|她家|以前|曾经|去年|前年', clause):
            foreign_context = True
        elif re.match(r'\s*(?:我家|我们家|家里|家中)(?:现在|目前)?', clause):
            foreign_context = False
        if foreign_context:
            continue
        if blocked.search(clause) or is_intake_question(clause):
            continue
        if re.search(r'不是|并非|没到|不到|不满|不少于|至少|至多|以上|以下|到\d|至\d', clause):
            continue
        for field, cue in _FIELD_CUES.items():
            if not re.search(cue, clause):
                continue
            if field.startswith('monthly_'):
                if re.search(r'每年|一年|年度|年费|每季|季度|每周|每天|两月|两个月|双月', clause):
                    continue
                if field != current_field and not re.search(r'每月|每个月|月[电水]|月燃气|月煤气|一月|一个月', clause):
                    continue
            if field == 'water_price_per_m3' and field != current_field and not has_water_price_unit(clause):
                continue
            value = strict_intake_answer(field, clause, hints)
            if value is not None:
                candidates.setdefault(field, []).append(value)
    # No cue: a response like '218元' inherits only the question it answers.
    if current_field and not blocked.search(text or ''):
        if not any(re.search(cue, text or '') for cue in _FIELD_CUES.values()):
            value = strict_intake_answer(current_field, text, hints)
            if value is not None:
                candidates.setdefault(current_field, []).append(value)
    # A reply containing two different amounts is not an instruction to take
    # whichever clause happened to be parsed last. Other clear fields survive.
    from .personalization import normalize_appliances
    for field, values in candidates.items():
        if field == 'appliances':
            candidates[field] = [normalize_appliances(value) for value in values]
    patch = {field: values[0] for field, values in candidates.items()
             if all(type(value) is type(values[0]) and value == values[0] for value in values)}
    return patch


def contextual_energy_correction(message, state, *, user_id, conversation_id):
    """A unit-labelled correction belongs only to the bound active energy task.

    No inference from naked numbers, old sessions or a task's replayed goal.
    The caller persists the typed patch with ``source_text=message`` so normal
    measurement metadata retains estimated/per_m3 and the actual user source.
    """
    if (not isinstance(message, str) or not isinstance(state, dict)
            or not user_id or user_id == 'anonymous' or not conversation_id
            or state.get('active_domain') != 'energy'):
        return {}
    tasks = state.get('task_envelopes') or {}
    envelope = tasks.get('energy') if isinstance(tasks, dict) else None
    if (not isinstance(envelope, dict) or envelope.get('status') != 'active'
            or envelope.get('user_id') != str(user_id)
            or envelope.get('conversation_id') != str(conversation_id)
            or envelope.get('domain', 'energy') != 'energy'
            or not envelope.get('task_id') or not envelope.get('goal')):
        return {}
    if (not has_water_price_unit(message) or is_intake_question(message)
            or re.search(r'假若|要是|假如|如果|假设|比如|例如|他家|她家|朋友|同事|邻居|别人|父母家|爸妈家|'
                         r'听说|据说|以前|之前|过去|去年|前年|曾经|不是|并非|可能|也许|不确定|不知道', message)):
        return {}
    patch = parse_intake_patch(message, 'water_price_per_m3')
    return ({'water_price_per_m3': patch['water_price_per_m3']}
            if 'water_price_per_m3' in patch else {})


__all__ = [
    "INTAKE_FIELDS", "intake_auto_enabled", "is_skip_message", "is_unknown_answer",
    "ask_question", "compute_intake_queue", "parse_field_answer", "strict_intake_answer",
    "is_intake_question", "intake_reply_control",
    "parse_intake_patch", "contextual_energy_correction",
]
