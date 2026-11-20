"""Progressive onboarding focused on facts that change low-carbon suggestions."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
import json

from user_profile.domain_mining import merge_domain_facts


@lru_cache(maxsize=1)
def _region_options():
    from paths import PROJECT_ROOT
    data = json.loads((PROJECT_ROOT / "config" / "regions-cn.json").read_text(encoding="utf-8"))
    provinces = deepcopy(data["provinces"])
    for province in provinces:
        if province["name"] in {"北京市", "天津市", "上海市", "重庆市"}:
            areas = [area for city in province.get("children", []) for area in city.get("children", [])]
            province["children"] = [{"code": province["code"] + "00", "name": province["name"], "children": areas}]
        else:
            province["children"] = [item for city in province.get("children", []) for item in
                                    (city.get("children", []) if city["name"] in
                                     {"省直辖县级行政区划", "自治区直辖县级行政区划"} else [city])]
    # These are selectable region labels, not fabricated administrative codes.
    provinces.extend({"code": code, "name": name, "children": [], "leaf": True} for code, name in
                     (("HK", "香港特别行政区"), ("MO", "澳门特别行政区"), ("TW", "台湾地区")))
    return provinces


def progressive_questions(interests):
    definitions = [
        ("region", "basic", "你常住在哪个城市或区县？", "region_select",
         deepcopy(_region_options()), "用于当地政策、气候与出行建议；选择城市即可，区县可暂不细分。"),
        ("primary_interests", "preferences", "你想先改善哪些方面？", "multi_choice",
         [{"value": item["id"], "label": item["icon"] + " " + item["name"]} for item in interests],
         "让首次建议优先围绕你关心的领域。"),
        ("priority", "preferences", "行动建议最应该照顾什么？", "single_choice",
         [{"value": value, "label": label} for value, label in
          (("easy", "方便、少折腾"), ("money", "省钱"), ("eco", "尽量减碳"), ("comfort", "舒适"))],
         "用你愿意投入的成本和精力安排建议。"),
        ("family_size", "home_energy", "你家通常有几个人一起生活？", "number_input",
         [], "估算家庭水电用量；不知道或不方便回答可以跳过。"),
        ("commute_mode", "travel", "你最常用的通勤方式是？", "single_choice",
         [{"value": value, "label": label} for value, label in
          (("subway", "地铁"), ("bus", "公交"), ("bike", "骑行"), ("walk", "步行"),
           ("drive", "开车"), ("mixed", "多种方式"), ("none", "无需通勤"))],
         "建议要符合你实际的日常出行条件。"),
        ("appliances", "home_energy", "你家正在使用哪些电器？", "multi_choice",
         [{"value": value, "label": label} for value, label in
          (("ac", "空调"), ("fridge", "冰箱"), ("washer", "洗衣机"),
           ("electric_water_heater", "电热水器"), ("gas_water_heater", "燃气热水器"),
           ("dishwasher", "洗碗机"), ("led_lights", "LED灯"))],
         "家庭节能方案只应针对你家实际已有的设备。"),
        ("behavior_stage", "preferences", "你目前更接近哪种状态？", "single_choice",
         [{"value": value, "label": label} for value, label in
          (("无意向", "先了解看看"), ("意向", "想改变，还没开始"), ("准备", "准备尝试"),
           ("行动", "已经在行动"), ("维持", "已成为习惯"))],
         "安排合适难度，不因一次问题就猜测你的行动阶段。"),
        ("response_length", "preferences", "你喜欢怎样的回答？", "single_choice",
         [{"value": value, "label": label} for value, label in
          (("short", "简短直接"), ("medium", "重点加步骤"), ("long", "详细解释"))],
         "让回答的信息量符合你的偏好。"),
    ]
    return [{"step": step, "field": field, "domain": domain, "question": title,
             "type": kind, "options": options, "why": why, "required": False,
             "skippable": True, "min_select": 0, "max_select": 5 if field == "primary_interests" else 7,
             "min": 1 if field == "family_size" else None, "max": 20 if field == "family_size" else None,
             "allow_other": field == "priority", "other_max_length": 120 if field == "priority" else None,
             "placeholder": None}
            for step, (field, domain, title, kind, options, why) in enumerate(definitions, 1)]


def submit_progressive_onboarding(manager, user_id, answers, skipped_fields=None):
    if not isinstance(answers, dict):
        raise ValueError("answers 必须是对象")
    questions = progressive_questions(manager.ECO_INTERESTS)
    specs = {item["field"]: item for item in questions}
    if set(answers) - set(specs):
        raise ValueError("包含不支持的问卷字段")
    skipped = skipped_fields or []
    if not isinstance(skipped, list) or any(not isinstance(field, str) or field not in specs for field in skipped):
        raise ValueError("skipped_fields 包含不支持的字段")
    normalized = {}
    for key, value in answers.items():
        if key in skipped or value is None or value == "" or value == []:
            continue
        spec = specs[key]
        allowed = {item["value"] for item in spec["options"] if "value" in item}
        if key == "region":
            if not isinstance(value, str) or not 2 <= len(value.strip()) <= 60:
                raise ValueError("常住地区应为2至60字的城市或区县")
            value = value.strip()
        elif key == "family_size":
            if isinstance(value, bool):
                raise ValueError("家庭人数应为1至20的整数")
            if isinstance(value, str) and value.isdigit():
                value = int(value)
            if not isinstance(value, int) or not 1 <= value <= 20:
                raise ValueError("家庭人数应为1至20的整数")
        elif key == "priority" and isinstance(value, dict):
            if set(value) != {"choice", "text"} or value.get("choice") != "other" or not isinstance(value.get("text"), str):
                raise ValueError("请填写有效的其他优先目标")
            value = value["text"].strip()
            if not 1 <= len(value) <= 120 or any(ord(char) < 32 or 127 <= ord(char) <= 159 or char in '\u2028\u2029' for char in value):
                raise ValueError("其他优先目标请填写1至120字的单行内容")
        elif spec["type"] == "multi_choice":
            if (not isinstance(value, list) or len(value) > spec["max_select"]
                    or any(not isinstance(item, str) or item not in allowed for item in value)):
                raise ValueError("多选答案包含不支持的选项")
            value = list(dict.fromkeys(value))
        elif not isinstance(value, str) or value not in allowed:
            raise ValueError("答案包含不支持的选项")
        normalized[key] = value
    result = {}
    def mutate(profile):
        facts = []
        def add(section, field, value):
            facts.append({"section": section, "field": field, "value": value})
        for key, value in normalized.items():
            if key == "region":
                add("basic_info", "region", value)
                add("behavior_profile.home_energy_usage", "city", value)
            elif key == "primary_interests":
                add("eco_profile", key, value)
                add("preference_learning", "confirmed_interests", value)
            elif key in ("priority", "family_size", "appliances"):
                add("behavior_profile.home_energy_usage", key, value)
                if key == "family_size":
                    add("basic_info", "family_type", str(value) if value < 5 else "5+")
            elif key == "commute_mode":
                add("behavior_profile.travel_habits", key, value)
            elif key == "behavior_stage":
                add("eco_profile", key, value)
            elif key == "response_length":
                add("preferences", key, value)
        updated, changed = merge_domain_facts(profile, facts, source="user_form")
        if "primary_interests" in normalized:
            learning = updated.setdefault("preference_learning", {})
            learning["rejected_topics"] = [topic for topic in learning.get("rejected_topics", [])
                                           if topic not in normalized["primary_interests"]]
        updated.update({"onboarding_completed": True, "onboarding_dismissed": False,
                        "onboarding_step": 8, "onboarding_version": 2,
                        "onboarding_skipped_fields": sorted(set(specs) - set(normalized)),
                        "onboarding_updated_at": datetime.now(timezone.utc).isoformat()})
        result["changed"] = changed
        result["skipped"] = updated["onboarding_skipped_fields"]
        return updated

    if not manager.mutate_profile(user_id, mutate):
        raise RuntimeError("问卷未能保存")
    from user_profile.domains import build_domain_summary
    return {"success": True, "completed": True, "version": 2, "updated_fields": result["changed"],
            "saved": True,
            "skipped_fields": result["skipped"],
            "domain_summary": build_domain_summary(manager.get_profile(user_id, refresh=True))}
