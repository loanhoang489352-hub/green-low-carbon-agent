"""Conservative domain mining: only explicit current self-reports are facts."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import re

from user_profile.conversation_facts import (
    _CLAUSE_SPLIT, _HISTORICAL, _HYPOTHETICAL, _INTRO, _QUESTION, _QUOTED, _UNCERTAIN,
)
from user_profile.domains import get_section


INTEREST_TERMS = {
    "low_carbon_travel": ("低碳出行", "绿色出行", "公交", "地铁", "骑行"),
    "energy_saving": ("节能", "节电", "节水", "家庭能源", "省电"),
    "diet_eco": ("低碳饮食", "素食", "饮食"),
    "green_consumption": ("绿色消费", "二手", "可持续消费"),
    "waste_classification": ("垃圾分类", "回收"),
}
_APPLIANCES = {"空调": "ac", "冰箱": "fridge", "洗衣机": "washer",
               "电热水器": "electric_water_heater", "燃气热水器": "gas_water_heater",
               "热水器": "water_heater", "洗碗机": "dishwasher", "LED灯": "led_lights"}
_PERSONAL = re.compile(r"^(?:我家|我们家|家里|家中|我的|我(?:平时|每天|通常|一般|现在|目前|习惯|一直|主要|经常|每月|每个月)*)")


def extract_domain_facts(message: str) -> list[dict]:
    if not isinstance(message, str) or not message.strip() or _HYPOTHETICAL.search(message):
        return []
    found = []
    def add(path, field, value, clause):
        found.append({"section": path, "field": field, "value": value, "evidence": clause[:180]})
    household_context = False
    for raw in _CLAUSE_SPLIT.split(_QUOTED.sub(" ", message)):
        clause = _INTRO.sub("", raw.strip()).strip()
        if re.match(r"^(?:我家|我们家|家里|家中)", clause):
            household_context = True
        elif household_context and re.match(r"^(?:有|已有|使用|房子|住房|面积|月电费|每月|月水费|月燃气费|空调|[\d一二三四五六七八九十两]+\s*[口个])", clause):
            clause = "我家" + clause
        elif re.match(r"^(?:他|她|他们|别人|朋友|同事)", clause):
            household_context = False
        if (not clause or _QUESTION.search(clause) or _HISTORICAL.search(clause)
                or _UNCERTAIN.search(clause) or not _PERSONAL.match(clause)):
            continue
        # Exclusions are explicit preferences, rather than negative ownership.
        if re.match(r"^我(?:现在|目前)?(?:不想|不要|不愿|不喜欢)", clause):
            for interest, terms in INTEREST_TERMS.items():
                if any(term in clause for term in terms):
                    add("preference_learning", "rejected_topics", [interest], clause)
            for phrase, action in (("缩短洗澡", "water_bathing_shorter"), ("缩短淋浴", "water_bathing_shorter"),
                                   ("动空调", "ac_temp_up_1c")):
                if phrase in clause:
                    add("behavior_profile.home_energy_usage", "excluded_actions", [action], clause)
            continue
        if re.search(r"不是|并非|没有|没住|不在|不住|不吃|不感兴趣|不喜欢|不关注|别人的|听说|据说|朋友|同事", clause):
            continue
        if re.match(r"^我(?:最|更|特别|一直|主要)?(?:关注|喜欢|对)", clause):
            interests = [key for key, terms in INTEREST_TERMS.items() if any(term in clause for term in terms)]
            if interests:
                add("eco_profile", "primary_interests", interests, clause)
                add("preference_learning", "confirmed_interests", interests, clause)
        modes = (("地铁", "subway"), ("公交", "bus"), ("骑车", "bike"), ("骑自行车", "bike"),
                 ("骑行", "bike"), ("步行", "walk"), ("走路", "walk"), ("开车", "drive"))
        if (re.match(r"^我(?:平时|每天|通常|一般|现在|目前|习惯|一直|主要|经常|上班|通勤|坐|乘|骑|开|步行|走路|日常出行)", clause)
                and re.search(r"通勤|上班|上下班|日常出行|平时出行", clause)):
            selected = {mode for term, mode in modes if term in clause}
            if len(selected) == 1:
                add("behavior_profile.travel_habits", "commute_mode", selected.pop(), clause)
            distance = re.search(r"(?:单程|通勤距离)(?:是|为|有)?\s*(\d+(?:\.\d+)?)\s*(?:公里|千米|km)", clause)
            if distance and 0 < float(distance[1]) <= 200:
                add("behavior_profile.travel_habits", "commute_distance_km", float(distance[1]), clause)
        if re.match(r"^我(?:平时|一直|主要|通常)?(?:吃素|是素食者|选择素食|习惯素食)", clause):
            add("behavior_profile.diet_habits", "dietary_preference", "vegetarian", clause)
        if re.match(r"^我(?:更|主要|平时|优先|倾向于|喜欢|更喜欢)*(?:购买|买|选择)二手", clause):
            add("behavior_profile.consumption_habits", "purchase_preference", "secondhand", clause)
        if re.match(r"^我(?:希望|想要|喜欢|更喜欢|偏好)", clause) and re.search(r"回答|回复|解释", clause):
            if re.search(r"简短|简洁|精简|短一点", clause):
                add("preferences", "response_length", "short", clause)
            elif re.search(r"详细|展开|细一点", clause):
                add("preferences", "response_length", "long", clause)
        if re.match(r"^(?:我家|我们家|家里|家中|我的房子)", clause):
            area = re.search(r"(?:房子|住房|面积)(?:是|为|有)?\s*(\d+(?:\.\d+)?)\s*(?:平米|平方米|㎡)", clause)
            if area and 5 <= float(area[1]) <= 1000:
                add("behavior_profile.home_energy_usage", "home_size_sqm", float(area[1]), clause)
            if re.search(r"(?:有|已有|使用|安装了|装了)", clause):
                appliances = []
                for term, key in _APPLIANCES.items():
                    if term in clause and not (term == "热水器" and re.search(r"电热水器|燃气热水器", clause)):
                        appliances.append(key)
                if appliances:
                    add("behavior_profile.home_energy_usage", "appliances", appliances, clause)
        for label, field in (("电费", "monthly_electricity_bill"), ("水费", "monthly_water_bill"),
                              ("燃气费", "monthly_gas_bill")):
            bill = re.search(r"(?:每月|每个月|月)\s*" + label + r"(?:是|为|有)?\s*(\d+(?:\.\d+)?)\s*[元块]", clause)
            if bill and re.match(r"^(?:我家|我们家|家里|家中|我的|我每月|我每个月)", clause) and 0 <= float(bill[1]) <= 100000:
                add("behavior_profile.home_energy_usage", field, float(bill[1]), clause)
        temp = re.search(r"空调(?:平时|一般|通常|设定|设置|开|设|调到|温度是|温度为)*\s*(\d+)\s*度", clause)
        if temp and re.match(r"^(?:我家|我们家|家里|家中|我的空调)", clause) and 16 <= int(temp[1]) <= 32:
            add("behavior_profile.home_energy_usage", "ac_temp_setting", int(temp[1]), clause)
    # Conflicting scalar evidence in a turn remains unresolved. Array facts merge.
    grouped = {}
    for item in found:
        grouped.setdefault((item["section"], item["field"]), []).append(item)
    result = []
    for items in grouped.values():
        if isinstance(items[0]["value"], list):
            item = deepcopy(items[-1])
            item["value"] = list(dict.fromkeys(value for candidate in items for value in candidate["value"]))
            result.append(item)
        elif all(item["value"] == items[0]["value"] for item in items):
            result.append(items[-1])
    return result


def merge_domain_facts(profile: dict, facts: list[dict], source="chat_explicit") -> tuple[dict, list[str]]:
    """Return a whole modified profile plus paths; caller performs one write."""
    updated = deepcopy(profile)
    changed = []
    now = datetime.now(timezone.utc).isoformat()
    for fact in facts:
        target = updated
        for part in fact["section"].split("."):
            target = target.setdefault(part, {})
        field, value = fact["field"], deepcopy(fact["value"])
        if isinstance(value, list):
            existing_values = list(target.get(field) or []) if source != "user_form" else []
            value = list(dict.fromkeys(existing_values + value))[:30]
        old_evidence = (target.get("_evidence") or {}).get(field) or {}
        if target.get(field) == value and old_evidence.get("value") == value and old_evidence.get("source") == source:
            continue
        target[field] = value
        target.setdefault("_evidence", {})[field] = {
            "source": source, "status": "confirmed", "confidence": 1.0,
            "value": deepcopy(value), "confirmed_at": now,
            "evidence": fact.get("evidence", "")[:180],
        }
        changed.append(fact["section"] + "." + field)
    return updated, changed
