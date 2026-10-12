"""Interpret feedback reasons without treating a complaint as a personal fact."""
import re


CATEGORY_ALIASES = {
    "出行": ("出行", "低碳出行", "low_carbon_travel", "通勤", "地铁", "公交", "骑行"),
    "家居": ("家居", "家庭节能", "节能", "省电", "energy_saving", "水电", "节电"),
    "饮食": ("饮食", "素食", "diet_eco"),
    "消费": ("消费", "二手", "green_consumption"),
    "垃圾分类": ("垃圾", "回收", "waste_classification"),
}


def categories_from_feedback(value):
    if not isinstance(value, str):
        return []
    return [category for category, terms in CATEGORY_ALIASES.items() if any(term in value for term in terms)]


def normalized_feedback_preferences(raw):
    raw = raw or {}
    def categories(key):
        values = raw.get(key) or []
        return list(dict.fromkeys(category for item in values for category in categories_from_feedback(item)))
    rejected_reasons = " ".join(str(item) for item in raw.get("negative_reasons", []))
    return {"liked_categories": categories("liked_categories"),
            "disliked_categories": categories("disliked_categories"),
            "prefer_simple": bool(raw.get("prefer_simple") or re.search(r"too_complex|太复杂|太难|难执行", rejected_reasons)),
            "avoid_expensive": bool(raw.get("avoid_expensive") or re.search(r"too_expensive|太贵|成本太高|不想花钱", rejected_reasons)),
            "request_verified_sources": bool(re.search(r"inaccurate|不准确|错误|harmful", rejected_reasons))}
