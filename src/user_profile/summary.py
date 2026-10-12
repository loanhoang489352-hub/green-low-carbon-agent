"""Build an inspectable profile summary without loading or changing stored data.

Structured profile fields are authoritative. Graph facts can fill legacy schema
gaps, but never replace an existing structured value (including an explicit
null). Household categories remain categories, rather than guessed headcounts.
"""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
import math
import re
from typing import Any


_MISSING = object()
_SOURCE_LABELS = {
    "chat_explicit": "用户在对话中明确提供",
    "user_form": "用户填写",
    "legacy_account_recovery": "历史恢复资料，待核对",
    "legacy_profile": "已保存的画像资料，待核对",
    "graph_projection": "图谱中的已保存事实，待核对",
    "missing": "尚未填写",
}
_CONFIRMED_SOURCES = frozenset(("chat_explicit", "user_form"))
_FAMILY_LABELS = {
    "1": "1人家庭（独居）",
    "2": "2人家庭",
    "3": "3人家庭",
    "4": "4人家庭",
    "3-4": "3至4人家庭（未提供精确人数）",
    "5+": "5人及以上家庭（未提供精确人数）",
}


def _mapping(value: Any) -> Mapping:
    return value if isinstance(value, Mapping) else {}


def _text(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _same_value(first: Any, second: Any) -> bool:
    # Python considers False == 0. They represent different facts here.
    return type(first) is type(second) and first == second


def _evidence(usage: Mapping, field: str, value: Any) -> tuple[str, str]:
    item = _mapping(_mapping(usage.get("_evidence")).get(field))
    source = item.get("source")
    if _same_value(item.get("value", _MISSING), value) and source in _SOURCE_LABELS:
        return source, "confirmed" if source in _CONFIRMED_SOURCES else "unconfirmed"
    return "legacy_profile", "unconfirmed"


def _region_display(value: str) -> str:
    """Translate a known city key without turning a province into a city."""
    try:
        from agent.energy.policies import CITY_TIER_PRICING

        lowered = value.casefold()
        for key, pricing in CITY_TIER_PRICING.items():
            if key == "default":
                continue
            chinese = next((alias for alias in pricing.city_aliases
                            if re.search(r"[\u4e00-\u9fff]", alias)), None)
            # An English city key or abbreviation has a precise city meaning.
            # Chinese input is already suitable for display; preserve its scope.
            english_aliases = [alias.casefold() for alias in pricing.city_aliases
                               if not re.search(r"[\u4e00-\u9fff]", alias)]
            if chinese and (lowered == key.casefold() or lowered in english_aliases):
                return chinese
    except ImportError:
        pass
    return value


def _family_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = int(value.strip()) if re.fullmatch(r"[0-9]{1,2}", value.strip()) else None
    if isinstance(value, int):
        return value if 1 <= value <= 20 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value) if 1 <= value <= 20 else None
    return None


def _field(value: Any = None, *, display: str = "未填写", source: str = "missing",
           status: str = "missing", path: str = "") -> dict[str, Any]:
    if source == "legacy_account_recovery" and status not in ("missing", "invalid"):
        display += "（历史恢复资料，待核对）"
    return {"value": deepcopy(value), "display": display, "source": source,
            "source_label": _SOURCE_LABELS.get(source, "已保存的画像资料，待核对"),
            "status": status, "path": path}


def _graph_fact(profile: Mapping, names: tuple[str, ...]) -> dict[str, Any] | None:
    """Only accept an unambiguous fact when all structured keys are absent."""
    graph = _mapping(profile.get("graph"))
    if graph.get("user_id") and profile.get("user_id") and graph["user_id"] != profile["user_id"]:
        return None
    nodes = graph.get("nodes") or []
    if isinstance(nodes, Mapping):
        nodes = list(nodes.values())
    if not isinstance(nodes, list):
        return None
    candidates = []
    for node in nodes:
        node = _mapping(node)
        props = _mapping(node.get("properties"))
        if node.get("node_type") not in ("household_fact", "demographic_fact", "profile_fact"):
            continue
        if props.get("field") not in names or props.get("value") is None:
            continue
        # Default/model guesses are not a safe source for personal facts.
        source = props.get("source") or "graph_projection"
        if source not in _SOURCE_LABELS or source == "missing":
            continue
        status = props.get("status")
        if status not in ("confirmed", "unconfirmed"):
            status = "confirmed" if source in _CONFIRMED_SOURCES else "unconfirmed"
        if source not in _CONFIRMED_SOURCES:
            status = "unconfirmed"
        candidates.append({"value": props["value"], "source": source,
                           "status": status, "path": "graph.nodes." + str(node.get("node_id", ""))})
    if not candidates or any(not _same_value(item["value"], candidates[0]["value"])
                             for item in candidates[1:]):
        return None
    return next((item for item in candidates if item["status"] == "confirmed"), candidates[0])


def _region_field(profile: Mapping, basic: Mapping, usage: Mapping) -> dict[str, Any]:
    region = basic.get("region", _MISSING)
    city = usage.get("city", _MISSING)
    # A saved household city can complement a blank onboarding region. It is a
    # structured value, not a graph inference, and its provenance is retained.
    if _text(region):
        source, status = (_evidence(basic, "region", region)
                          if "region" in _mapping(basic.get("_evidence")) else ("user_form", "confirmed"))
        if "region" not in _mapping(basic.get("_evidence")) and _same_value(city, region):
            source, status = _evidence(usage, "city", city)
        return _field(region, display=_region_display(region.strip()), source=source,
                      status=status, path="basic_info.region")
    if _text(city):
        source, status = _evidence(usage, "city", city)
        return _field(city, display=_region_display(city.strip()), source=source,
                      status=status, path="behavior_profile.home_energy_usage.city")
    if region is not _MISSING or city is not _MISSING:
        return _field(path="basic_info.region" if region is not _MISSING
                      else "behavior_profile.home_energy_usage.city")
    graph = _graph_fact(profile, ("region", "city"))
    if graph and _text(graph["value"]):
        return _field(**graph, display=_region_display(graph["value"].strip()))
    return _field()


def _age_field(profile: Mapping, basic: Mapping) -> dict[str, Any]:
    # Prefer the canonical field; a present null must not revive an old alias.
    for key in ("age_group", "age_range"):
        if key in basic:
            value = basic[key]
            text = _text(value)
            if text:
                label = ("56岁及以上" if text == "56+" else text
                         if "岁" in text else text + "岁")
                source, status = _evidence(basic, key, value) if key in _mapping(basic.get("_evidence")) else ("user_form", "confirmed")
                return _field(value, display=label, source=source, status=status,
                              path="basic_info." + key)
            return _field(path="basic_info." + key)
    graph = _graph_fact(profile, ("age_group", "age_range"))
    if graph and _text(graph["value"]):
        text = graph["value"].strip()
        label = "56岁及以上" if text == "56+" else text if "岁" in text else text + "岁"
        return _field(**graph, display=label)
    return _field()


def _family_field(profile: Mapping, basic: Mapping, usage: Mapping) -> dict[str, Any]:
    for data, key, path in ((usage, "family_size", "behavior_profile.home_energy_usage.family_size"),
                            (basic, "family_size", "basic_info.family_size")):
        if key in data:
            value = data[key]
            count = _family_count(value)
            if count is not None:
                source, status = (_evidence(usage, key, value) if data is usage
                                  else ("user_form", "confirmed"))
                return _field(count, display=f"{count}人家庭", source=source,
                              status=status, path=path)
            # A present but missing/invalid exact value prevents graph fallback.
            # An explicit onboarding category can still describe the household.
            return _family_category(basic, exact_path=path, exact_value=value)
    if "family_type" in basic:
        return _family_category(basic)
    graph = _graph_fact(profile, ("family_size",))
    if graph:
        count = _family_count(graph["value"])
        if count is not None:
            graph["value"] = count
            return _field(**graph, display=f"{count}人家庭")
    return _field()


def _family_category(basic: Mapping, *, exact_path: str = "", exact_value: Any = None) -> dict[str, Any]:
    category = basic.get("family_type")
    key = str(category).strip() if isinstance(category, (str, int)) and not isinstance(category, bool) else ""
    if key in _FAMILY_LABELS:
        source, status = (_evidence(basic, "family_type", category)
                          if "family_type" in _mapping(basic.get("_evidence")) else ("user_form", "confirmed"))
        return _field(category, display=_FAMILY_LABELS[key], source=source,
                      status=status, path="basic_info.family_type")
    if exact_value is not None:
        return _field(exact_value, display="人数记录无效，需核对", source="legacy_profile",
                      status="invalid", path=exact_path)
    return _field(path=exact_path or "basic_info.family_type")


def build_profile_summary(profile: Mapping | None) -> dict[str, Any]:
    """Return ``fields``, readable ``summary`` and ``family_context``.

    ``fields`` contains region, age_group and family. Each has the selected
    value/display/source/source_label/status/path, so callers can show why a
    value appears. No database, environment, caches, or managers are consulted.
    """
    profile = _mapping(profile)
    basic = _mapping(profile.get("basic_info"))
    usage = _mapping(_mapping(profile.get("behavior_profile")).get("home_energy_usage"))
    fields = {"region": _region_field(profile, basic, usage),
              "age_group": _age_field(profile, basic),
              "family": _family_field(profile, basic, usage)}
    summary = "；".join(label + "：" + fields[key]["display"]
                        for key, label in (("region", "地区"), ("age_group", "年龄段"), ("family", "家庭")))
    return {"fields": fields, "summary": summary, "family_context": fields["family"]["display"]}


__all__ = ["build_profile_summary"]
