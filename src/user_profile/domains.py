"""Domain views over the canonical JSON profile, with inspectable provenance.

This is a read model, not a second profile store. Defaults and repeated topic
mentions must never become confirmed personal facts without user evidence.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import math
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
        "shower_minutes": "每次淋浴时长", "shower_flow_lpm": "花洒流量",
        "showers_per_person_week": "每人每周淋浴次数", "water_price_per_m3": "水价",
        "already_doing": "已经在做的行动", "excluded_actions": "不接受的家庭行动"}),
    "diet_consumption": ("饮食与消费", "behavior_profile", {
        "diet_habits.dietary_preference": "饮食选择",
        "consumption_habits.purchase_preference": "消费选择"}),
    "preferences": ("兴趣与回答偏好", "", {
        "eco_profile.primary_interests": "关注领域", "eco_profile.behavior_stage": "行动阶段",
        "preferences.response_length": "回答长度", "preferences.content_depth": "内容深度"}),
}

FIELD_UNITS = {
    "family_size": "人", "home_size_sqm": "m²", "commute_distance_km": "km",
    "monthly_electricity_bill": "CNY", "monthly_water_bill": "CNY", "monthly_gas_bill": "CNY",
    "ac_temp_setting": "°C", "shower_minutes": "min/次", "shower_flow_lpm": "L/min",
    "showers_per_person_week": "次/人/周", "water_price_per_m3": "CNY/m³",
}

DOMAIN_ALIASES: dict[str, tuple[str, ...]] = {
    "travel": ("travel",),
    "energy": ("home_energy",),
    "home_energy": ("home_energy",),
    "diet": ("diet_consumption",),
    "diet_consumption": ("diet_consumption",),
    "basic": ("basic",),
    "preferences": ("preferences",),
}


def resolve_profile_domains(domain: str | None) -> tuple[str, ...] | None:
    """Resolve a business domain or alias (including 'energy' -> 'home_energy') to profile domain keys."""
    if not domain:
        return None
    key = str(domain).strip().lower()
    if key in DOMAIN_ALIASES:
        return DOMAIN_ALIASES[key]
    if key in DOMAIN_FIELDS:
        return (key,)
    return None


def _confidence(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and 0 <= value <= 1 else None


def _intake_is_newer(intake: dict, evidence: dict) -> bool:
    answer_time = intake.get("updated_at")
    fact_time = evidence.get("confirmed_at") or evidence.get("observed_at")
    if not answer_time:
        return False
    if not fact_time:
        return True
    try:
        return datetime.fromisoformat(answer_time) >= datetime.fromisoformat(fact_time)
    except (TypeError, ValueError):
        return False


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
            matches = "value" in evidence and type(evidence["value"]) is type(value) and evidence["value"] == value
            source = evidence.get("source", "legacy_profile") if matches else "legacy_profile"
            status = evidence.get("status", "confirmed" if source in ("user_form", "chat_explicit")
                                  else "unconfirmed") if matches else "unconfirmed"
            if source not in ("user_form", "chat_explicit") and status == "confirmed":
                status = "inferred" if source == "topic_learning" else "unconfirmed"
            if matches and evidence.get("estimated") and status not in ("unknown", "skipped", "missing"):
                status = "estimated"
            present = value is not None and value != "" and value != [] and value != {}
            intake = ((section.get("_intake") or {}).get(key or field) or {}) if domain == "home_energy" else {}
            intake_applies = intake.get("status") in ("unknown", "skipped") and (not present or _intake_is_newer(intake, evidence))
            if intake_applies:
                status, source, value, present = intake["status"], "chat_intake", None, False
            elif matches and status in ("unknown", "skipped", "missing"):
                value, present = None, False
            elif not present:
                status, source = "missing", "missing"
            confidence = _confidence(evidence.get("confidence", 1.0 if status in ("confirmed", "estimated")
                                                and source in ("user_form", "chat_explicit") else None)) if matches and not intake_applies else None
            observed_at = intake.get("updated_at") if intake_applies else evidence.get("observed_at") if matches else None
            confirmed_at = evidence.get("confirmed_at") if matches and not intake_applies else None
            total_present += int(present)
            total_confirmed += int(status == "confirmed")
            items.append({"field": key or field, "label": field_label,
                          "path": ".".join(part for part in (full_parent, key or field) if part),
                          "value": deepcopy(value), "source": source, "status": status,
                          "confidence": confidence, "unit": FIELD_UNITS.get(key or field),
                          "estimated": status == 'estimated',
                          "period": evidence.get('period') if matches and not intake_applies else None,
                          "confirmed_at": confirmed_at, "observed_at": observed_at,
                          "updated_at": confirmed_at or observed_at, "revision": profile.get("updated_at")})
        domains[domain] = {"label": label, "fields": items,
                           "confirmed_count": sum(item["status"] == "confirmed" for item in items),
                           "present_count": sum(item["value"] is not None and item["value"] != ""
                                                and item["value"] != [] and item["value"] != {} for item in items)}
    return {"domains": domains, "confirmed_count": total_confirmed,
            "present_count": total_present, "updated_at": profile.get("updated_at"),
            "storage": {"primary": "sqlite_json", "graph": "sqlite_projection",
                        "obsidian": "optional_export"}}


def profile_memory_context(profile: dict, domain: str | None = None) -> dict:
    """A bounded, domain-specific snapshot for prompts and working memory.

    Only confirmed facts enter the compatible ``confirmed`` map. ``fact_evidence``
    preserves other explicitly labelled states for inspection, without promoting
    them to confirmation; short-term questions are not promoted here.
    Supports business domain aliases (e.g. ``energy`` -> ``home_energy``) so
    travel turns never pull irrelevant household size/area facts.
    """
    view = build_domain_summary(profile)
    resolved = resolve_profile_domains(domain)
    if resolved is not None:
        selected = {k: view["domains"][k] for k in resolved if k in view["domains"]}
    else:
        selected = view["domains"]
    confirmed = {key: {item["field"]: deepcopy(item["value"])
                       for item in data["fields"] if item["status"] == "confirmed"}
                 for key, data in selected.items()}
    return {"confirmed": confirmed,
            "estimates": {key: {item['field']: {'value': deepcopy(item['value']),
                         'estimated': True, 'period': item.get('period'), 'source': item['source']}
                         for item in data['fields'] if item['status'] == 'estimated'}
                         for key, data in selected.items()},
            "fact_evidence": {key: {item["field"]: {name: deepcopy(item.get(name)) for name in (
                "value", "source", "status", "confidence", "estimated", "unit", "period",
                "observed_at", "confirmed_at", "revision")}
                for item in data["fields"] if item["status"] != "missing"}
                for key, data in selected.items()},
            "intake_answers": {key: {item["field"]: {"status": item["status"], "value": None,
                "observed_at": item["observed_at"], "revision": item["revision"]}
                for item in data["fields"] if item["status"] in ("unknown", "skipped")}
                for key, data in selected.items()},
            "inferred_interests": list((profile.get("preference_learning") or {}).get("inferred_interests") or [])[:5],
            "profile_updated_at": profile.get("updated_at"), "authority": "current_profile"}
