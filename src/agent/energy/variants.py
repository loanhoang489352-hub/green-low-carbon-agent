"""Build focused household action plans from the already guarded action pool.

The three views choose a small set of actions for the coming week. They never
invent devices, savings or extra actions to make the views look different.
Unknown amounts are kept separate from a measured or calculated zero.
"""
from __future__ import annotations

from copy import deepcopy
import math
from typing import Any, Dict, List, Optional


_ANNUAL_PERIODS = {"year", "annual"}
_NUMERIC_KINDS = {"reference", "calculated", "measured"}
_METRICS = ("estimated_saving_cny", "estimated_saving_co2_kg",
            "estimated_saving_kwh", "estimated_saving_water_m3")
_FIELD_LABELS = {
    "family_size": "家庭人数", "ac_temp_setting": "空调制冷设定温度",
    "shower_minutes": "每次淋浴分钟数", "shower_flow_lpm": "实测花洒流量",
    "showers_per_person_week": "每人每周淋浴次数", "water_price_per_m3": "实际水价",
}
_LOW_DISRUPTION_ORDER = {
    "fridge_temp_setting": 0, "ac_clean_filter": 1,
    "water_repair_drip": 2, "washer_full_load": 3,
    "rice_cooker_insulation": 4, "range_hood_short_use": 5,
    "gas_stove_pot_match": 6, "gas_stove_flame_adjust": 7,
    "water_heater_temp_down": 8, "water_heater_off_peak": 9,
    "ac_temp_up_1c": 10, "water_bathing_shorter": 11,
}


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def quantified_fields(action: Dict[str, Any]) -> List[str]:
    """Return metrics with an explicit annual basis, including genuine zeros.

    New actions mark the metrics themselves. Old reports need conservative
    inference: in particular a water action's zero CO2 is not a CO2 estimate.
    """
    if (action.get("estimate_period") not in _ANNUAL_PERIODS
            or action.get("estimate_kind") not in _NUMERIC_KINDS):
        return []
    explicit = action.get("quantified_fields")
    if isinstance(explicit, list) and explicit:
        return [key for key in _METRICS
                if key in explicit and _finite_number(action.get(key)) is not None]
    fields = []
    cny = _finite_number(action.get("estimated_saving_cny"))
    if cny is not None and (cny > 0 or action.get("estimate_kind") in {"calculated", "measured"}):
        fields.append("estimated_saving_cny")
    for key in _METRICS[1:]:
        value = _finite_number(action.get(key))
        if value is None:
            continue
        if value > 0:
            fields.append(key)
        elif key in ("estimated_saving_co2_kg", "estimated_saving_kwh"):
            # Older electric reference actions use the same electricity basis.
            kwh = _finite_number(action.get("estimated_saving_kwh"))
            if action.get("category") == "electricity" and kwh is not None and kwh > 0:
                fields.append(key)
    return fields


def annotate_action(action: Dict[str, Any], profile: Dict[str, Any]) -> Dict[str, Any]:
    """Explain applicability using supplied facts; list missing calculation inputs."""
    result = deepcopy(action)
    action_id = str(result.get("id", ""))
    missing: List[str] = []
    if action_id.startswith("ac_"):
        reason = "家庭设备记录中有空调。"
        setting = profile.get("ac_temp_setting")
        if action_id == "ac_temp_up_1c":
            if setting is not None:
                reason += f"已记录设定温度 {setting}°C，制冷时可在舒适范围内试调高1°C。"
            else:
                missing.append(_FIELD_LABELS["ac_temp_setting"])
                reason += "先核对当前温度和运行模式；仅在制冷且有舒适余量时尝试。"
            missing.extend(("空调实际制冷功率与使用时长", "实际电价套餐"))
        else:
            missing.extend(("滤网实际状况", "设备型号与清洁前后的用电记录"))
    elif action_id == "fridge_temp_setting":
        reason = "家庭设备记录中有冰箱，优先检查已有设备，无需添置设备。"
        missing.extend(("冰箱型号及说明书", "调整前后的实际用电记录"))
    elif action_id == "water_bathing_shorter":
        people = profile.get("family_size")
        reason = f"按已记录的 {people} 人家庭安排每人一次舒适的小尝试。" if people else "先从一次舒适的小尝试开始。"
        missing.extend(label for key, label in _FIELD_LABELS.items()
                       if key != "ac_temp_setting" and profile.get(key) is None)
        reason += "已填参数优先代入用水公式；缺参数使用已标注的情景范围，可补充实测值提高准确度。"
    elif action_id.startswith("water_heater_"):
        reason = "设备记录中有电热水器，按说明书检查运行设置。"
        missing.extend(("热水器型号及运行记录", "峰谷套餐与定时功能"))
    elif action_id == "washer_full_load":
        reason = "设备记录中有洗衣机，可结合家庭衣物量安排合理装载，不超载。"
        missing.extend(("洗衣机单次用电及每周洗涤次数", "实际电价套餐"))
    elif action_id == "led_replace_incandescent":
        reason = "画像已记录仍有白炽灯，才考虑同亮度替换。"
        missing.extend(("白炽灯数量、功率与使用时长", "采购费用与实际电价"))
    elif action_id == "water_repair_drip":
        reason = "画像已确认有滴漏，先定位并安排维修。"
        missing.extend(("滴漏实测流量与持续时间", "维修费用与实际水价"))
    elif result.get("category") == "gas":
        reason = "只使用家庭设备记录中已有的燃气设备，遵守设备说明书与安全要求。"
        missing.extend(("燃气设备的实际用量", "实际燃气单价"))
    else:
        reason = "从已通过家庭设备和排除条件检查的行动中选择。"
        if result.get("estimate_kind") == "qualitative":
            missing.append("设备运行基线与可核对的估算依据")
    result["fit_reason"] = result.get("fit_reason") or reason
    result["missing_information"] = list(dict.fromkeys(result.get("missing_information") or missing))
    result["quantified_fields"] = quantified_fields(result)
    return result


def summarize_actions(actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Keep single-action references separate from unallocated joint effects."""
    from .combination import assess_combination

    assessment = assess_combination(actions)
    result: Dict[str, Any] = {"action_count": len(actions)}
    for metric, suffix in (("estimated_saving_cny", "cny"),
                           ("estimated_saving_co2_kg", "co2")):
        value = assessment["metrics"][metric]
        result["annual_saving_cny" if suffix == "cny" else "annual_saving_co2_kg"] = value["combined_value"]
        result["independent_action_reference_sum_cny" if suffix == "cny" else
               "independent_action_reference_sum_co2_kg"] = value["reference_sum"]
        result[f"quantified_{suffix}_count"] = value["quantified_count"]
        result[f"unknown_{suffix}_count"] = value["unknown_count"]
    result["combination_assessment"] = assessment
    result["estimate_note"] = assessment["note"]
    return result


def _basis(profile: Dict[str, Any]) -> str:
    facts = []
    if profile.get("family_size"):
        facts.append(f"{profile['family_size']}人家庭")
    if profile.get("city"):
        from .policies import city_display_name
        facts.append(city_display_name(str(profile["city"])))
    bill = _finite_number(profile.get("monthly_electricity_bill"))
    if bill is not None:
        facts.append(f"月电费{bill:g}元（尚未分摊到各设备）")
    appliances = profile.get("appliances")
    if isinstance(appliances, list) and appliances:
        facts.append("已有设备：" + "、".join(str(value) for value in appliances))
    if profile.get("uses_gas") is False:
        facts.append("不使用燃气")
    if profile.get("already_doing") or profile.get("excluded_actions"):
        facts.append("已避开正在做及明确排除的措施")
    return "；".join(facts) or "当前已记录的家庭资料"


def build_variant_plans(plan_dict: Dict[str, Any], profile: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """Choose at most three suitable actions per focus, preserving evidence.

    Money and carbon views select only actions that can actually be compared on
    that metric. Their unknown candidates remain in the complete action pool.
    Insufficient data is explained rather than manufacturing distinct plans.
    """
    household = profile if isinstance(profile, dict) else plan_dict.get("profile_snapshot") or {}
    if not isinstance(household, dict):
        household = {}
    if plan_dict.get("blocked"):
        household = {}
    actions = [annotate_action(action, household) for action in ([] if plan_dict.get("blocked") else plan_dict.get("actions", []))
               if isinstance(action, dict)]
    easy = sorted(actions, key=lambda action: (
        _finite_number(action.get("difficulty")) if _finite_number(action.get("difficulty")) is not None else 3,
        _LOW_DISRUPTION_ORDER.get(str(action.get("id", "")), 8), str(action.get("id", ""))))[:3]
    selected = {"easy": easy}
    metric_fields = {"money": "estimated_saving_cny", "carbon": "estimated_saving_co2_kg"}
    for key, metric in metric_fields.items():
        eligible = [action for action in actions if metric in quantified_fields(action)
                    and float(action[metric]) > 0]
        selected[key] = sorted(eligible, key=lambda action: (
            -float(action[metric]), _finite_number(action.get("difficulty")) or 3,
            str(action.get("id", ""))))[:3]
    texts = {
        "easy": ("少折腾优先", "本周先做最多3项容易开始的行动", "先按执行难度，再优先不影响舒适的设备检查，减少同时改变习惯的负担。"),
        "money": ("省钱优先", "本周先做最多3项已有费用估算依据的行动", "按可核对的年度费用参考潜力选行动；未能估算的措施先补资料，不当作零收益。"),
        "carbon": ("减碳优先", "本周先做最多3项已有减排依据的行动", "按可核对的年度减排参考潜力选行动；不把错峰自动算作减排，不为节碳牺牲舒适或安全。"),
    }
    result = {}
    for key, picks in selected.items():
        title, description, rationale = texts[key]
        note = ""
        if key in metric_fields:
            unknown = sum(metric_fields[key] not in quantified_fields(action) for action in actions)
            if not picks:
                has_estimate = any(metric_fields[key] in quantified_fields(action) for action in actions)
                note = ("已有年度估算未显示正向节省潜力，暂不选入这一方案。" if has_estimate else
                        "当前没有可用于这一目标比较的年度估算。")
                note += "请按少折腾方案先试做并补充数据，暂不承诺最优方案。"
            elif unknown:
                note = f"还有{unknown}项候选尚不能按这一目标估算；当前比较仅覆盖有依据的行动。"
        result[key] = {
            "title": title, "description": description, "rationale": "依据：" + _basis(household) + "。" + rationale,
            "actions": picks, "summary": summarize_actions(picks),
            "distinction_note": note, "unselected_count": len(actions) - len(picks),
        }
    for key, variant in result.items():
        ids = {action.get("id") for action in variant["actions"]}
        same = [other["title"] for other_key, other in result.items()
                if other_key != key and ids and ids == {action.get("id") for action in other["actions"]}]
        if same:
            variant["distinction_note"] += " 当前资料下与" + "、".join(same) + "选中了相同措施；目标不同不代表应凭空添加措施。"
    return result
