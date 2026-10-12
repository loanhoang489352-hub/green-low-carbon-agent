"""Domain views over the canonical JSON profile, with inspectable provenance.

This is a read model, not a second profile store. Defaults and repeated topic
mentions must never become confirmed personal facts without user evidence.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any


DOMAIN_FIELDS = {
    "basic": ("基础与家庭", "basic_info", {
        "region": "常住地区", "age_group": "年龄段", "family_type": "家庭构成"}),
    "travel": ("日常出行", "behavior_profile.travel_habits", {
        "commute_mode": "通勤方式", "commute_distance_km": "单程通勤距离"}),
    "home_energy": ("家庭能源", "behavior_profile.home_energy_usage", {
        "family_size": "家庭人数", "city": "家庭所在城市", "appliances": "已有家电",
        "home_size_sqm": "住房面积", "monthly_electricity_bill": "每月电费",
        "monthly_water_bill": "每月水费", "monthly_gas_bill": "每月燃气费",
        "ac_temp_setting": "空调温度", "uses_gas": "使用燃气", "priority": "行动优先目标",
        "excluded_actions": "不接受的家庭行动"}),
    "diet_consumption": ("饮食与消费", "behavior_profile", {
        "diet_habits.dietary_preference": "饮食选择",
        "consumption_habits.purchase_preference": "消费选择"}),
    "preferences": ("兴趣与回答偏好", "", {
        "eco_profile.primary_interests": "关注领域", "eco_profile.behavior_stage": "行动阶段",
        "preferences.response_length": "回答长度", "preferences.content_depth": "内容深度"}),
}


def get_section(profile: dict, path: str) -> dict:
    current = profile
    for part in path.split(".") if path else []:
        current = current.get(part, {}) if isinstance(current, dict) else {}
    return current if isinstance(current, dict) else {}


def build_domain_summary(profile: dict | None) -> dict[str, Any]:
    profile = profile or {}
    domains = {}
    total_confirmed = total_present = 0
    for domain, (label, section_path, fields) in DOMAIN_FIELDS.items():
        items = []
        for field, field_label in fields.items():
            parent, _, key = field.rpartition(".")
            full_parent = ".".join(part for part in (section_path, parent) if part)
            section = get_section(profile, full_parent)
            value = section.get(key or field)
            evidence = (section.get("_evidence") or {}).get(key or field) or {}
            matches = type(evidence.get("value")) is type(value) and evidence.get("value") == value
            source = evidence.get("source", "legacy_profile") if matches else "legacy_profile"
            status = evidence.get("status", "confirmed" if source in ("user_form", "chat_explicit")
                                  else "unconfirmed") if matches else "unconfirmed"
            if source not in ("user_form", "chat_explicit") and status == "confirmed":
                status = "inferred" if source == "topic_learning" else "unconfirmed"
            present = value is not None and value != "" and value != [] and value != {}
            if not present:
                status, source = "missing", "missing"
            total_present += int(present)
            total_confirmed += int(status == "confirmed")
            items.append({"field": key or field, "label": field_label,
                          "path": ".".join(part for part in (full_parent, key or field) if part),
                          "value": deepcopy(value), "source": source, "status": status,
                          "confidence": evidence.get("confidence", 1.0 if status == "confirmed" else None),
                          "updated_at": evidence.get("confirmed_at") or evidence.get("observed_at")})
        domains[domain] = {"label": label, "fields": items,
                           "confirmed_count": sum(item["status"] == "confirmed" for item in items),
                           "present_count": sum(item["status"] != "missing" for item in items)}
    return {"domains": domains, "confirmed_count": total_confirmed,
            "present_count": total_present, "updated_at": profile.get("updated_at"),
            "storage": {"primary": "sqlite_json", "graph": "sqlite_projection",
                        "obsidian": "optional_export"}}


def profile_memory_context(profile: dict, domain: str | None = None) -> dict:
    """A bounded, domain-specific snapshot for prompts and working memory.

    Only confirmed facts enter the authoritative snapshot. Inferred interests
    are explicitly separate, and short-term questions are not promoted here.
    """
    view = build_domain_summary(profile)
    selected = {domain: view["domains"][domain]} if domain in view["domains"] else view["domains"]
    confirmed = {key: {item["field"]: deepcopy(item["value"])
                       for item in data["fields"] if item["status"] == "confirmed"}
                 for key, data in selected.items()}
    return {"confirmed": confirmed,
            "inferred_interests": list((profile.get("preference_learning") or {}).get("inferred_interests") or [])[:5],
            "profile_updated_at": profile.get("updated_at"), "authority": "current_profile"}
