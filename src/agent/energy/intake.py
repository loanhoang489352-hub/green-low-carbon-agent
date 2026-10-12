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

# (field, question, example, kind) 顺序即提问顺序:硬阻断优先,量化增益次之。
INTAKE_FIELDS = (
    ("family_size", "家里一共几口人？", "3口人", "blocker"),
    ("appliances", "家里有哪些主要家电？", "空调、冰箱、电热水器、洗衣机", "blocker"),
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

# 跳过口令:用户可在任意一步说「跳过/够了」提前出方案
_SKIP_PATTERN = re.compile(r"(?:跳过|算了|先出方案|直接给方案|出方案吧|够了|可以了|不用问了)")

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
    from .policies import CITY_TIER_PRICING
    return bool(city) and (city == "default" or city in CITY_TIER_PRICING)


def compute_intake_queue(profile) -> list:
    """按优先级返回还缺哪些字段(空列表 = 无需补数)。

    profile 为 HouseholdProfile(resolve_profile 之后)。缺值语义:None / 空串 / 空列表。
    用户已明确答过"不知道"的字段(profile.declined_intake_fields)不再出队。
    """
    bills = ("monthly_electricity_bill", "monthly_water_bill", "monthly_gas_bill")
    has_bill = any((getattr(profile, k) or 0) > 0 for k in bills)
    city = getattr(profile, "city", "") or ""
    city_known = _city_known(city)
    has_ac = any("空调" in (a or "") for a in (profile.appliances or []))
    declined = set(getattr(profile, "declined_intake_fields", None) or [])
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


__all__ = [
    "INTAKE_FIELDS", "intake_auto_enabled", "is_skip_message", "is_unknown_answer",
    "ask_question", "compute_intake_queue", "parse_field_answer",
]
