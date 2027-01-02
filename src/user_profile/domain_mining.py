"""Conservative domain mining: only explicit current self-reports are facts."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import re

from user_profile.conversation_facts import (
    _CLAUSE_SPLIT, _HISTORICAL, _INTRO, _QUESTION, _QUOTED, _UNCERTAIN, current_self_report,
)
from user_profile.quantities import parse_monthly_bill, parse_water_price


INTEREST_TERMS = {
    "low_carbon_travel": ("低碳出行", "绿色出行", "公交", "地铁", "骑行"),
    "energy_saving": ("节能", "节电", "节水", "家庭能源", "省电"),
    "diet_eco": ("低碳饮食", "素食", "饮食"),
    "green_consumption": ("绿色消费", "二手", "可持续消费"),
    "waste_classification": ("垃圾分类", "回收"),
}
_APPLIANCES = {"空调": "ac", "冰箱": "fridge", "洗衣机": "washer",
               "电热水器": "electric_water_heater", "燃气热水器": "gas_water_heater",
               "热水器": "water_heater", "洗碗机": "dishwasher", "LED灯": "led_lights",
               "燃气灶": "gas_stove", "电饭煲": "电饭煲", "烘干机": "烘干机",
               "电视": "电视", "电暖器": "电暖器", "微波炉": "微波炉", "电磁炉": "电磁炉"}
_PERSONAL = re.compile(r"^(?:我家|我们家|家里|家中|我的|我(?:平时|每天|通常|一般|现在|目前|习惯|一直|主要|经常|每月|每个月)*)")
_AMBIGUOUS = re.compile(r"还是|或者|或是|可能|也许|不确定|记不清|\d\s*(?:到|至|[-~～])\s*\d")
_APPROX = re.compile(r"大概|大约|差不多|约|左右|上下")
_QUANTITY_PREFIX = r"(?:是|为|有|大概|大约|约|差不多|一般|平均|[：:\s])*"
_PERIODS = {'monthly_electricity_bill': 'month', 'monthly_electricity_kwh': 'month',
            'monthly_water_bill': 'month',
            'monthly_gas_bill': 'month', 'shower_minutes': 'per_shower',
            'shower_flow_lpm': 'minute', 'showers_per_person_week': 'week_per_person',
            'water_price_per_m3': 'per_m3', 'commute_distance_km': 'one_way'}
_MEASUREMENT_CUES = {'monthly_electricity_bill': '电费', 'monthly_electricity_kwh': '用电|电量|度电|千瓦时|kwh',
    'monthly_water_bill': '水费',
    'monthly_gas_bill': '燃气费|煤气费', 'home_size_sqm': '面积|住房|房子',
    'ac_temp_setting': '空调', 'shower_minutes': '淋浴|洗澡|冲凉',
    'shower_flow_lpm': '花洒|流量', 'showers_per_person_week': '每周|一周',
    'water_price_per_m3': '水价|每吨|每立方米|每方', 'commute_distance_km': '单程|通勤距离'}


def measurement_metadata(message: str, field: str) -> dict:
    """Describe a user-given measurement, never turn an assumption into a fact."""
    parts = _CLAUSE_SPLIT.split(_QUOTED.sub(' ', message or ''))
    cue = _MEASUREMENT_CUES.get(field)
    relevant = [part for part in parts if cue and re.search(cue, part)]
    text = ' '.join(relevant) if relevant else (message or '')
    estimated = field in _MEASUREMENT_CUES and bool(_APPROX.search(text))
    return {'estimated': estimated, 'status': 'estimated' if estimated else 'confirmed',
            **({'period': _PERIODS[field]} if field in _PERIODS else {})}


def extract_household_patch(message: str, *, energy_context: bool = False) -> dict:
    """Safe, explicit household fields; bare slot values need a slot interpreter."""
    from user_profile.conversation_facts import parse_explicit_profile_updates
    patch = deepcopy(parse_explicit_profile_updates(message, energy_context=energy_context)['home_energy_usage'])
    patch.update({item['field']: deepcopy(item['value']) for item in extract_domain_facts(message)
                  if item['section'] == 'behavior_profile.home_energy_usage'})
    return patch


_MODES = (("地铁", "subway"), ("公交", "bus"), ("骑车", "bike"), ("骑自行车", "bike"),
          ("骑行", "bike"), ("步行", "walk"), ("走路", "walk"), ("开车", "drive"))
_NEGATIVE_MODE = re.compile(r'(?:不再|不|没再|没有|没|未)(?:坐|乘坐|乘|搭乘|搭|骑|开|走|步行|骑行|用|再坐)')
_TEMPORARY = re.compile(r'今天|昨天|明天|暂时|临时|这次|本次|这周|本周|这两天|这几天')
_HOME = re.compile(r'^(?:我家|我们家|家里|家中)')


def _self_clauses(message):
    text = _QUOTED.sub(' ', current_self_report(message))
    text = re.sub(r'(?:但(?:是)?|不过|可是|而是)(?=我|有|没|不|未|改)', '，', text)
    household = commute = False
    for raw in _CLAUSE_SPLIT.split(text):
        clause = _INTRO.sub('', raw.strip()).strip()
        clause = re.sub(r'^补充精算参数[：:]\s*', '', clause).strip()
        if (not clause or _QUESTION.search(clause) or _HISTORICAL.search(clause)
                or _TEMPORARY.search(clause) or _AMBIGUOUS.search(clause)
                or re.search(r'朋友|同事|邻居|他家|她家|父母家|爸妈家|别人|他说|她说', clause)):
            household = commute = False
            continue
        if _HOME.match(clause):
            household, commute = True, False
        elif clause.startswith('我'):
            household = False
            commute = bool(re.search(r'通勤|上班|上下班|地铁|公交|开车|骑车', clause))
        elif household and re.match(r'^(?:有|已有|使用|不用|不使用|没|未装|房子|住房|面积|月电费|电费|月均用电|月用电|每月用电|每个月用电|用电|水费|燃气费|煤气费|每月|月水费|月燃气费|夏天|夏季|冬天|冬季|空调|淋浴|洗澡|每次|花洒|每人|每周|水价|[\d一二三四五六七八九十两]+\s*[口个])', clause):
            clause = '我家' + clause
        elif not household and re.match(
            r'^(?:月均用电|月用电|每月用电|每个月用电|(?:夏天|夏季|冬天|冬季)?空调(?:平时|一般|通常|常|经常|习惯|固定|设定|设置|开|设|调到))',
            clause,
        ):
            clause = '我家' + clause
        elif commute and re.match(r'^(?:改为|改成|改坐|换成)', clause):
            clause = '我现在' + clause
        elif re.match(r'^(?:他|她|他们)', clause):
            household = commute = False
        if _PERSONAL.match(clause):
            yield clause


def current_exclusions(message: str) -> dict[str, set[str]]:
    """Precise denials only remove corresponding prior observations."""
    excluded = {}
    for clause in _self_clauses(message):
        denial = re.fullmatch(r'(?:我家|我们家|家里|家中)(?:现在|目前|已经)?'
                              r'(?:没有|没装|没安装|未安装|没|已拆掉)(.+?)(?:了)?', clause)
        if denial:
            objects = re.split(r'和|、|及|与', denial[1])
            values = {_APPLIANCES[x] for x in objects if x in _APPLIANCES}
            if values:
                excluded.setdefault('appliances', set()).update(values)
        if (not _HOME.match(clause) and _NEGATIVE_MODE.search(clause)
                and re.search(r'上班|通勤|上下班', clause)):
            modes = {mode for term, mode in _MODES if term in clause}
            if len(modes) == 1:
                excluded.setdefault('commute_mode', set()).update(modes)
    return excluded


def extract_domain_facts(message: str) -> list[dict]:
    if not isinstance(message, str) or not message.strip():
        return []
    found = []
    def add(path, field, value, clause):
        # Approximation is meaningful for a quantity, not uncertain ownership or a mode.
        if _APPROX.search(clause) and type(value) not in (int, float):
            return
        found.append({"section": path, "field": field, "value": value, "evidence": clause[:180],
                      "metadata": measurement_metadata(clause, field)})
    for clause in _self_clauses(message):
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
        if re.fullmatch(r"(?:我家|我们家|家里|家中)(?:现在|目前)?(?:不用|不使用|没有)燃气[了。\s]*", clause):
            add('behavior_profile.home_energy_usage', 'uses_gas', False, clause)
            continue
        if re.fullmatch(r"(?:我家|我们家|家里|家中)(?:现在|目前)?(?:用|使用|有)燃气[了。\s]*", clause):
            add('behavior_profile.home_energy_usage', 'uses_gas', True, clause)
            continue
        if re.search(r"不是|并非|没有|不用|不使用|未使用|没用|没装|未安装|尚未|没买|不买|没住|不在|不住|不吃|不感兴趣|不喜欢|不关注|不知道|不清楚|别人的|听说|据说|朋友|同事|建议|应该|打算|准备|计划|将要|即将|想买|要买", clause):
            continue
        if re.match(r"^我(?:最|更|特别|一直|主要)?(?:关注|喜欢|对)", clause):
            interests = [key for key, terms in INTEREST_TERMS.items() if any(term in clause for term in terms)]
            if interests:
                add("eco_profile", "primary_interests", interests, clause)
                add("preference_learning", "confirmed_interests", interests, clause)
        if (re.match(r"^我(?:平时|每天|通常|一般|现在|目前|习惯|一直|主要|经常|上班|通勤|坐|乘|骑|开|步行|走路|日常出行)", clause)
                and not re.search(r'不|没|未', clause)
                and re.search(r"通勤|上班|上下班|日常出行|平时出行", clause)):
            selected = {mode for term, mode in _MODES if term in clause}
            if len(selected) == 1:
                add("behavior_profile.travel_habits", "commute_mode", selected.pop(), clause)
            distance = re.search(r"(?:单程|通勤距离)" + _QUANTITY_PREFIX + r"(\d+(?:\.\d+)?)\s*(?:公里|千米|km)", clause)
            if distance and 0 < float(distance[1]) <= 200:
                add("behavior_profile.travel_habits", "commute_distance_km", float(distance[1]), clause)
        if re.match(r"^我(?:平时|一直|主要|通常)?(?:吃素|是素食者|选择素食|习惯素食)", clause):
            add("behavior_profile.diet_habits", "dietary_preference", "vegetarian", clause)
        if re.match(r"^我(?:更|主要|平时|优先|倾向于|喜欢|更喜欢)*(?:购买|买|选择)二手", clause):
            add("behavior_profile.consumption_habits", "purchase_preference", "secondhand", clause)
        if re.match(r"^我(?:希望|想要|喜欢|更喜欢|偏好)", clause) and re.search(r"回答|回复|解释", clause):
            from user_profile.theory_profile import mentions as behavior_mentions
            if behavior_mentions(clause):
                pass  # A target-specific ELM preference must not overwrite global response style.
            elif re.search(r"简短|简洁|精简|短一点", clause):
                add("preferences", "response_length", "short", clause)
            elif re.search(r"详细|展开|细一点", clause):
                add("preferences", "response_length", "long", clause)
        if re.match(r"^(?:我家|我们家|家里|家中|我的房子)", clause):
            area = re.search(r"(?:房子|住房|面积)" + _QUANTITY_PREFIX + r"(\d+(?:\.\d+)?)\s*(?:平米|平方米|㎡|平)", clause)
            if not area and re.search(r"^(?:我家|我们家|家里|家中)(?:现在|目前)?(?:换了|换成|搬进|住进|住在|买了|有|是)", clause):
                area = re.search(r"(?:换了|换成|搬进|住进|住在|买了|有|是)(?:一套|一间|个)?\s*(\d+(?:\.\d+)?)\s*(?:平米|平方米|㎡|平)(?:的)?(?:房子|住房|住宅|家)", clause)
            if area and 5 <= float(area[1]) <= 1000:
                add("behavior_profile.home_energy_usage", "home_size_sqm", float(area[1]), clause)
            if re.search(r"(?:有|已有|使用|安装了|装了)", clause) and not re.search(r'没|未|不再', clause):
                appliances = []
                for term, key in _APPLIANCES.items():
                    if term in clause and not (term == "热水器" and re.search(r"电热水器|燃气热水器", clause)):
                        appliances.append(key)
                if appliances:
                    add("behavior_profile.home_energy_usage", "appliances", appliances, clause)
                    if any(key in appliances for key in ('gas_stove', 'gas_water_heater')):
                        add('behavior_profile.home_energy_usage', 'uses_gas', True, clause)
        for label, field in (("电费", "monthly_electricity_bill"), ("水费", "monthly_water_bill"),
                              ("燃气费", "monthly_gas_bill")):
            bill = parse_monthly_bill(clause, field)
            monthly = bool(re.search(r"每月|每个月|月(?:电费|水费|燃气费|煤气费)|元\s*/\s*月", clause))
            if (bill is not None and monthly and re.match(r'^(?:我家|我们家|家里|家中|我的|我每月|我每个月)', clause)
                    and not re.search(r"每年|全年|一年|年度|每两月|每两个月", clause)):
                add("behavior_profile.home_energy_usage", field, bill, clause)
        kwh_match = re.search(
            r"(?:每月|每个月|月均|月)用电(?:量)?" + _QUANTITY_PREFIX + r"(\d+(?:\.\d+)?)\s*(?:度电?|千瓦时|kwh)",
            clause,
            flags=re.IGNORECASE,
        )
        if (kwh_match and re.match(r'^(?:补充精算参数[：:]\s*)?(?:我家|我们家|家里|家中|我的|我每月|我每个月|月均|每月|月)', clause)
                and not re.search(r"每年|全年|一年|年度|每两月|每两个月", clause)):
            kwh_val = float(kwh_match[1])
            if 0 < kwh_val <= 10000:
                add("behavior_profile.home_energy_usage", "monthly_electricity_kwh", kwh_val, clause)
        temp = re.search(r"空调(?:平时|一般|通常|常|经常|习惯|固定|设定|设置|开|设|调到|温度是|温度为)*" + _QUANTITY_PREFIX + r"(\d+)\s*(?:度|℃)", clause)
        if temp and re.match(r"^(?:我家|我们家|家里|家中|我的空调)", clause) and 16 <= int(temp[1]) <= 32:
            add("behavior_profile.home_energy_usage", "ac_temp_setting", int(temp[1]), clause)
        if re.match(r'^(?:我家|我们家|家里|家中|我的)', clause):
            water_price = parse_water_price(clause)
            if water_price is not None:
                add('behavior_profile.home_energy_usage', 'water_price_per_m3', water_price, clause)
            measurements = (
                ('shower_minutes', r'(?:淋浴|洗澡|冲凉)(?:每次)?' + _QUANTITY_PREFIX + r'(\d+(?:\.\d+)?)\s*(?:分钟|分)', 0, 120),
                ('shower_flow_lpm', r'(?:花洒|淋浴流量)(?:每分钟|流量|出水量)*' + _QUANTITY_PREFIX + r'(\d+(?:\.\d+)?)\s*(?:升|[Ll])', 0, 50),
                ('showers_per_person_week', r'(?:每人)?(?:每周|一周)(?:洗澡|淋浴)?' + _QUANTITY_PREFIX + r'(\d+(?:\.\d+)?)\s*次', 0, 21))
            for field, pattern, low, high in measurements:
                match = re.search(pattern, clause)
                if match and low < float(match[1]) <= high:
                    add('behavior_profile.home_energy_usage', field, float(match[1]), clause)
    # Derive estimated monthly_electricity_bill from monthly_electricity_kwh when bill CNY not separately stated
    # so GUARD_ZERO_USAGE clears without fabricating a confirmed bill.
    has_elec_bill = any(
        item["section"] == "behavior_profile.home_energy_usage" and item["field"] == "monthly_electricity_bill"
        for item in found
    )
    if not has_elec_bill:
        kwh_items = [
            item for item in found
            if item["section"] == "behavior_profile.home_energy_usage" and item["field"] == "monthly_electricity_kwh"
        ]
        if kwh_items and all(item["value"] == kwh_items[0]["value"] for item in kwh_items):
            derived_bill = round(float(kwh_items[-1]["value"]) * 0.55, 2)
            found.append({
                "section": "behavior_profile.home_energy_usage",
                "field": "monthly_electricity_bill",
                "value": derived_bill,
                "evidence": kwh_items[-1]["evidence"],
                "metadata": {
                    "estimated": True,
                    "status": "estimated",
                    "period": "month",
                    "derived_from": "monthly_electricity_kwh",
                },
            })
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


def merge_domain_facts(profile: dict, facts: list[dict], source="chat_explicit", *,
                       exclusions=None, source_digest=None) -> tuple[dict, list[str]]:
    """Return a whole modified profile plus paths; caller performs one write."""
    updated = deepcopy(profile)
    changed = []
    now = datetime.now(timezone.utc).isoformat()
    for field, values in (exclusions or {}).items():
        section = 'travel_habits' if field == 'commute_mode' else 'home_energy_usage'
        target = (updated.get('behavior_profile') or {}).get(section) or {}
        previous = target.get(field)
        evidence = target.get('_evidence') or {}
        if isinstance(previous, list) and values.intersection(previous):
            remaining = [item for item in previous if item not in values]
            target[field] = remaining
            evidence[field] = {**(evidence.get(field) or {}), 'value': deepcopy(remaining),
                               'confirmed_at': now}
        elif isinstance(previous, str) and previous in values:
            target.pop(field, None)
            evidence.pop(field, None)
        else:
            continue
        changed.append('behavior_profile.' + section + '.' + field)
    for fact in facts:
        target = updated
        for part in fact["section"].split("."):
            target = target.setdefault(part, {})
        field, value = fact["field"], deepcopy(fact["value"])
        if isinstance(value, list):
            existing_values = list(target.get(field) or []) if source != "user_form" else []
            value = list(dict.fromkeys(existing_values + value))[:30]
        old_evidence = (target.get("_evidence") or {}).get(field) or {}
        if (source == 'chat_explicit' and old_evidence.get('source') == 'user_form'
                and old_evidence.get('value') == target.get(field) == value):
            continue
        metadata = fact.get('metadata') or {}
        status = metadata.get('status', 'confirmed')
        if (target.get(field) == value and old_evidence.get("value") == value and old_evidence.get("source") == source
                and old_evidence.get('status', 'confirmed') == status
                and old_evidence.get('period') == metadata.get('period')):
            continue
        target[field] = value
        provenance = {}
        if source_digest:
            if isinstance(value, list):
                # Never claim previously confirmed form/list entries as new chat facts.
                origins = old_evidence.get('chat_additions') or {}
                provenance['chat_additions'] = {
                    str(item): origins.get(str(item)) if item in existing_values else source_digest
                    for item in value if item not in existing_values or origins.get(str(item))}
            else:
                provenance['source_digest'] = source_digest
        target.setdefault("_evidence", {})[field] = {
            "source": source, "status": status, "estimated": bool(metadata.get('estimated')),
            **({'period': metadata['period']} if metadata.get('period') else {}), "confidence": 1.0,
            "value": deepcopy(value), "confirmed_at": now,
            "evidence": fact.get("evidence", "")[:180],
            **provenance,
        }
        changed.append(fact["section"] + "." + field)
    return updated, changed
