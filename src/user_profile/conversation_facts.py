"""Persist current profile facts only from explicit first-person statements.

Mentioning a city, appliance, example, or suggested action is not a profile edit.
The parser is deliberately conservative. The profile manager remains responsible
for projecting canonical fields to the graph in the same database transaction.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import logging
import re
from typing import Any

_log = logging.getLogger(__name__)


_HYPOTHETICAL = re.compile(r"如果|假如|假设|假若|要是|倘若|例如|比如|举例|示例|样例|模拟|扮演")
_QUESTION = re.compile(r"[?？]|[吗么呢]\s*$|是不是|是否|能否|可否|能不能|要不要|怎么|怎样|如何|为什么|为何|多少")
_NEGATED = re.compile(r"不是|并非|不住|没住|没有|不在|不想|不愿|不考虑")
_HISTORICAL = re.compile(r"以前|之前|原来|曾经|过去")
_UNCERTAIN = re.compile(r"还是|或者|或是|可能|也许|大概|大约|左右")
_INTRO = re.compile(r"^(?:\s*(?:你好|您好|对了|其实|补充一下|更正一下|纠正一下|更新一下|请记住|记住|目前|现在)[：:\s]*)*")
_NUMBER = r"(?:[0-9]{1,2}|[一二三四五六七八九十两]{1,3})"
_FAMILY = re.compile(
    r"^(?:"
    r"(?:我家|我们家|家里|家中)(?:(?:现在|目前|一共|共有|总共|总计|是|有|住着|住了|为)\s*)*"
    r"|(?:我的)?家庭人数(?:(?:现在|目前|是|为)[：:\s]*)*[：:\s]*"
    r"|我们(?:家)?(?:现在|目前)?(?:一共|总共|共有)\s*"
    r")(?P<number>" + _NUMBER + r")\s*(?:口人|(?:个)?人)(?!工|造|次|民|气)"
)
_AGE = re.compile(r"^(?:我今年|我现在|我的年龄(?:现在)?(?:是|为))\s*[：:]?\s*(?P<age>[0-9]{1,3})\s*岁")
_AGE_GROUP = re.compile(
    r"^我的年龄段(?:现在|目前)?(?:是|为|[：:])\s*(?P<group>"
    r"18\s*[-—–~～至]\s*25|26\s*[-—–~～至]\s*35|36\s*[-—–~～至]\s*45|"
    r"46\s*[-—–~～至]\s*55|56\s*(?:\+|岁以上|及以上))(?![0-9])"
)
_RESIDENCE = re.compile(
    r"^(?:"
    r"(?:我家|我们家|我的家)(?:现在|目前)?(?:住在|位于|在)"
    r"|我(?:现在|目前)?(?:住在|居住在|居住于)"
    r"|我的(?:常住)?(?:地区|居住地|所在地|城市)(?:现在|目前)?(?:是|为|[：:])"
    r")\s*"
)
_PREFERENCE = re.compile(
    r"^(?:我(?:现在|目前)?(?:想|希望|更想|更希望|更重视|更看重|更关注|倾向于|选择|偏好)\s*"
    r"(?:优先)?(?:保持)?(?P<personal>省钱|省电费|省水费|降低开支|舒适|舒服|少折腾|省事|方便|简单)"
    r"|(?:保持)?(?P<direct>省钱|舒适|舒服|少折腾|省事|方便|简单)优先)"
)
_PRIORITY_SHORTCUT = re.compile(
    r"^(?:家庭节能建议|家庭节能方案|节能建议|节能方案)\s*"
    r"(?:保持)?(?P<shortcut>省钱|舒适|舒服|少折腾|省事|方便|简单)优先$"
)
_PRIORITY_VALUE = {
    "省钱": "money", "省电费": "money", "省水费": "money", "降低开支": "money",
    "舒适": "comfort", "舒服": "comfort", "少折腾": "easy", "省事": "easy",
    "方便": "easy", "简单": "easy",
}
_PRIORITY_TERMS = re.compile("|".join(map(re.escape, _PRIORITY_VALUE)))
_PRIORITY_REJECT = re.compile(
    r"不要|别(?:再|以|把|按|给|用|将)?|不需要|不采用|不必|不再|不优先|不以|不能|"
    r"并不|未必|不想|不愿|不考虑|不是|并非|没有|不在|还是|或者|或是|或|可能|也许|"
    r"大概|大约|左右|朋友|同事|邻居|他家|她家|父母家|爸妈家|他说|她说|别人|按钮|示例"
)
_QUOTED = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|"[^"\n]*"|\'[^\'\n]*\'')
_CLAUSE_SPLIT = re.compile(r"[，,。；;\n]+|(?<=[！？!?])")


def _integer(token: str) -> int | None:
    if token.isdigit():
        return int(token)
    digits = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
    if token in digits:
        return digits[token]
    if token == "十":
        return 10
    if token.startswith("十") and token[1:] in digits:
        return 10 + digits[token[1:]]
    if token == "二十":
        return 20
    return None


def _full_city_names() -> dict[str, str]:
    """Use each existing pricing city's full Chinese name, never province aliases."""
    from agent.energy.policies import CITY_TIER_PRICING
    names = {}
    for key, pricing in CITY_TIER_PRICING.items():
        if key == "default":
            continue
        name = next((alias for alias in pricing.city_aliases
                     if len(alias) >= 2 and re.fullmatch(r"[\u4e00-\u9fff]+", alias)), None)
        if name:
            names[name] = key
    return names


def _region(statement: str) -> tuple[str, str] | None:
    prefix = _RESIDENCE.match(statement)
    if not prefix:
        return None
    names = _full_city_names()
    if not names:
        return None
    full_names = "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
    location = re.compile(
        r"(?P<region>(?:[\u4e00-\u9fff]{2,12}(?:省|自治区)\s*)?"
        r"(?P<city>" + full_names + r")(?:市)?"
        r"(?:\s*[\u4e00-\u9fff]{1,8}(?:区|县|旗)){0,2})"
    ).match(statement[prefix.end():])
    if not location:
        return None
    tail = statement[prefix.end() + location.end():].strip()
    # A street named 南京路 is not evidence of residence in 南京市.
    if re.match(r"路|街|大道|巷|站|机场|火车站", tail):
        return None
    if re.search(r"旅游|旅行|出差|临时|暂住|出发", tail):
        return None
    return re.sub(r"\s+", "", location.group("region")), names[location.group("city")]


def _only_value(values: list[Any]) -> Any | None:
    """Contradictory statements in one message require clarification."""
    unique = []
    for value in values:
        if value not in unique:
            unique.append(value)
    return unique[0] if len(unique) == 1 else None


def extract_priority_preference(message: str) -> str | None:
    """One explicit priority shared by profile facts and task constraints.

    The exact suggestions emitted by energy chat are user choices when sent
    back as a message. Mentioning, quoting, negating or asking about a choice
    is not a choice. Conflicting categories remain unresolved instead of
    choosing the first keyword. This function never writes a profile.
    """
    if not isinstance(message, str) or not message.strip() or _HYPOTHETICAL.search(message):
        return None
    priorities = []
    for raw in _CLAUSE_SPLIT.split(_QUOTED.sub(" ", message)):
        clause = _INTRO.sub("", raw.strip()).strip()
        if (not clause or _QUESTION.search(clause) or _HISTORICAL.search(clause)
                or _PRIORITY_REJECT.search(clause)):
            continue
        match = _PRIORITY_SHORTCUT.fullmatch(clause) or _PREFERENCE.match(clause)
        if not match:
            continue
        categories = {_PRIORITY_VALUE[token] for token in _PRIORITY_TERMS.findall(clause)}
        if len(categories) != 1:
            # Do not accept an earlier positive clause if this same message
            # contains a recognized but conflicting choice.
            return None
        priorities.append(categories.pop())
    return _only_value(priorities)


def parse_explicit_profile_updates(message: str) -> dict[str, dict[str, Any]]:
    """Return only explicitly stated current family, residence, age and priority."""
    empty = {"basic_info": {}, "home_energy_usage": {}}
    if not isinstance(message, str) or not message.strip() or _HYPOTHETICAL.search(message):
        return empty
    # Quoted examples and another person's reported words are not self reports.
    text = _QUOTED.sub(" ", message)
    family_values, regions, ages = [], [], []
    household_context = False
    for raw_clause in _CLAUSE_SPLIT.split(text):
        clause = _INTRO.sub("", raw_clause.strip()).strip()
        if re.match(r"^(?:我家|我们家|家里|家中)", clause):
            household_context = True
        elif household_context and re.match(r"^" + _NUMBER + r"\s*(?:口人|个人|人)$", clause):
            clause = "我家有" + clause
        elif re.match(r"^(?:他|她|他们|别人|朋友|同事)", clause):
            household_context = False
        if (not clause or _QUESTION.search(clause) or _NEGATED.search(clause)
                or _HISTORICAL.search(clause) or _UNCERTAIN.search(clause)):
            continue
        family = _FAMILY.match(clause)
        trip_group = (clause.startswith("我们") and not clause.startswith("我们家")
                      and re.search(r"旅游|旅行|出游|出差|同行|拼车|组队", clause))
        if family and not trip_group and not re.search(r"以上|以下|差不多", clause):
            number = _integer(family.group("number"))
            if number is not None and 1 <= number <= 20:
                family_values.append(number)
                # Compact current self-report: "我家3人住北京". Reuse the
                # residence validator rather than treating any city mention as home.
                tail = clause[family.end():].strip()
                residence = re.fullmatch(r'(?:住在|住|在)([\u4e00-\u9fff]{2,16})', tail)
                if residence:
                    compact_region = _region('我住在' + residence[1])
                    if compact_region:
                        regions.append(compact_region)
        region = _region(clause)
        if region:
            regions.append(region)
        age_range = _AGE_GROUP.match(clause)
        if age_range:
            token = age_range.group("group")
            values = re.findall(r"[0-9]+", token)
            ages.append("56+" if len(values) == 1 else "-".join(values))
        else:
            age = _AGE.match(clause)
            if age and not re.search(r"以上|以下|差不多", clause[age.end():]):
                number = int(age.group("age"))
                if 18 <= number <= 120:
                    ages.append(next(group for limit, group in (
                        (25, "18-25"), (35, "26-35"), (45, "36-45"),
                        (55, "46-55"), (120, "56+")) if number <= limit))
    basic, usage = empty["basic_info"], empty["home_energy_usage"]
    family = _only_value(family_values)
    if family is not None:
        usage["family_size"] = family
        basic["family_type"] = str(family) if family < 5 else "5+"
    region = _only_value(regions)
    if region is not None:
        basic["region"], usage["city"] = region
    age = _only_value(ages)
    if age is not None:
        basic["age_group"] = age
    priority = extract_priority_preference(message)
    if priority is not None:
        usage["priority"] = priority
    return empty


def apply_explicit_profile_updates(manager, user_id: str, message: str) -> dict[str, Any]:
    """Write changed canonical values once; manager projects them to its graph."""
    from user_profile.domain_mining import extract_domain_facts, merge_domain_facts
    from user_profile.domains import profile_memory_context
    from user_profile.theory_profile import mine as mine_theory, merge as merge_theory
    parsed = parse_explicit_profile_updates(message)
    domain_facts = extract_domain_facts(message)
    theory_events = mine_theory(message)
    groups: dict[str, list[tuple[str, str, Any]]] = {}
    for key, value in parsed["home_energy_usage"].items():
        groups.setdefault(key, []).append(("usage", key, value))
    aliases = {"family_type": "family_size", "region": "city"}
    for key, value in parsed["basic_info"].items():
        groups.setdefault(aliases.get(key, key), []).append(("basic", key, value))
    result = {"updated_fields": [], "saved": False, "status": "unchanged", "revision": "",
              "candidate_count": len(groups) + len(domain_facts) + len(theory_events), "skill": "profile_mining", "version": "2.2.0"}
    if (not groups and not domain_facts and not theory_events) or manager is None or not user_id or user_id == "anonymous":
        if manager is not None and user_id and user_id != 'anonymous':
            result['revision'] = manager.get_profile(user_id, refresh=True).get('updated_at', '')
        return result
    def mutate(current):
        basic = deepcopy(current.get("basic_info") or {})
        behavior = current.get("behavior_profile") or {}
        usage = deepcopy(behavior.get("home_energy_usage") or {})
        sections = {"basic": basic, "usage": usage}

        def already_confirmed(section: str, key: str, value: Any) -> bool:
            evidence = sections[section].get("_evidence") or {}
            item = evidence.get(key) or {}
            return (item.get("value") == value
                    and item.get("source") in ("chat_explicit", "user_form")
                    and item.get("status") not in ("unconfirmed", "inferred", "rejected", "pending"))

        changed = [field for field, targets in groups.items()
                   if any(sections[section].get(key) != value
                          or not already_confirmed(section, key, value)
                          for section, key, value in targets)]
        now = datetime.now(timezone.utc).isoformat()
        changed_sections = set()
        for field in changed:
            for section, key, value in groups[field]:
                target = sections[section]
                target[key] = deepcopy(value)
                evidence = target.setdefault("_evidence", {})
                evidence[key] = {"source": "chat_explicit", "status": "confirmed",
                                 "confidence": 1.0, "value": deepcopy(value), "confirmed_at": now}
                changed_sections.add(section)
        updates = {}
        if "basic" in changed_sections:
            updates["basic_info"] = basic
        if "usage" in changed_sections:
            updates["behavior_profile"] = {"home_energy_usage": usage}
        # Assemble all domains before writing, so the JSON and graph projection are
        # committed together even when the turn supplies several types of facts.
        for section, fields in updates.items():
            if isinstance(fields, dict):
                current.setdefault(section, {}).update(fields)
            else:
                current[section] = fields
        merged, domain_changed = merge_domain_facts(current, domain_facts)
        theory_changed=[]
        if theory_events:
            merged, theory_changed = merge_theory(merged, theory_events)
        if not changed and not domain_changed and not theory_changed:
            return False
        result["updated_fields"] = changed + domain_changed + (['theory_profile'] if theory_changed else [])
        return merged

    if not manager.mutate_profile(user_id, mutate):
        raise RuntimeError("显式画像更新未能保存")
    # This receipt describes the canonical transaction. Revision readback and
    # memory snapshots are optional post-commit projections: their failure
    # cannot retroactively turn a committed fact into an uncommitted one.
    result["saved"] = bool(result["updated_fields"])
    result['status'] = 'saved' if result['saved'] else 'unchanged'
    try:
        current_profile = manager.get_profile(user_id, refresh=True)
        result['revision'] = current_profile.get('updated_at', '')
    except Exception as error:
        _log.warning('Committed profile revision read unavailable: %s', type(error).__name__)
        result.setdefault('projection_errors', []).append('revision_read_unavailable')
        return result
    if not result["saved"]:
        return result
    try:
        result["memory_snapshot"] = profile_memory_context(current_profile)
    except Exception as error:
        _log.warning('Committed profile memory snapshot unavailable: %s', type(error).__name__)
        result.setdefault('projection_errors', []).append('memory_snapshot_unavailable')
    return result
