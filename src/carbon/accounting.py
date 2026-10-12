"""Shared carbon accounting. Activity data never establish verified credits.

The registry is authoritative for factors; caller-provided factors, verification
claims and calculated carbon quantities cannot override it. CO2 and lifecycle
CO2e estimates remain separate boundaries and must not be added together.
"""

from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import lru_cache
import json
import math
from numbers import Real
from typing import Any, Dict, Optional

from paths import CONFIG_DIR


ELECTRICITY_CO2_BOUNDARY = "electricity_generation_co2"
ELECTRICITY_LIFECYCLE_BOUNDARY = "electricity_lifecycle"
DIRECT_OPERATION_BOUNDARY = "direct_vehicle_operation_only"


@lru_cache(maxsize=1)
def _registry() -> Dict[str, Any]:
    with (CONFIG_DIR / "carbon_factors.json").open(encoding="utf-8") as handle:
        return json.load(handle)


def factor_registry() -> Dict[str, Any]:
    """Return an independent copy; callers cannot mutate the active registry."""
    return deepcopy(_registry())


def validate_nonnegative_amount(value: Any, field: str = "amount") -> float:
    """Reject booleans, nonnumeric values, NaN/infinity and negative quantities."""
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{field} must be a finite nonnegative number")
    try:
        numeric = float(value)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{field} must be a finite nonnegative number") from error
    if not math.isfinite(numeric) or numeric < 0:
        raise ValueError(f"{field} must be a finite nonnegative number")
    return numeric


@dataclass(frozen=True)
class ElectricityFactor:
    geography: str
    value: float
    gas: str
    factor_unit: str
    boundary: str
    reporting_year: int
    published_at: str
    source_url: str
    publisher: str
    version: str
    id: str
    methodology: str
    source_title: str
    requested_geography: str = ""
    geography_fallback: bool = False

    @property
    def kg_co2_per_kwh(self) -> float:
        """Compatibility for the existing operational electricity planner."""
        if self.gas != "CO2":
            raise ValueError("A CO2e lifecycle factor cannot be read as kg CO2/kWh")
        return self.value

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def electricity_factor_for(
    city_or_province: Optional[str] = None,
    boundary: str = ELECTRICITY_CO2_BOUNDARY,
) -> ElectricityFactor:
    registry = _registry()
    if not isinstance(boundary, str) or boundary not in registry["electricity"]:
        raise ValueError("Unsupported electricity accounting boundary")
    entry = registry["electricity"][boundary]
    if city_or_province is not None and not isinstance(city_or_province, str):
        raise ValueError("city_or_province must be a string")
    raw = (city_or_province or "").strip()
    region = registry["city_to_province"].get(raw.lower(), raw)
    if region.endswith(("省", "市")):
        region = region[:-1]
    region = {"广西壮族自治区": "广西", "内蒙古自治区": "内蒙古",
              "新疆维吾尔自治区": "新疆", "宁夏回族自治区": "宁夏"}.get(region, region)
    region = registry["city_to_province"].get(region.lower(), region)
    geography = region if region in entry["values"] else "全国"
    return ElectricityFactor(
        geography=geography, value=entry["values"][geography],
        gas=entry["gas"], factor_unit=entry["factor_unit"], boundary=entry["boundary"],
        reporting_year=entry["reporting_year"], published_at=entry["published_at"],
        source_url=entry["source_url"], publisher=entry["publisher"],
        version=entry["version"], id=entry["id"], methodology=entry["methodology"],
        source_title=entry["source_title"], requested_geography=raw,
        geography_fallback=bool(raw and geography != region),
    )


def calculate_electricity_emission(
    kwh: float, city_or_province: Optional[str] = None,
    boundary: str = ELECTRICITY_CO2_BOUNDARY,
) -> float:
    kwh = validate_nonnegative_amount(kwh, "kwh")
    return round(kwh * electricity_factor_for(city_or_province, boundary).value, 8)


_ALIASES = {
    "公交": "bus", "公共交通": "bus", "公交车": "bus", "地铁": "metro",
    "步行": "walk", "walking": "walk", "骑行": "bike", "cycling": "bike",
    "步行/骑行": "bike", "自驾": "drive", "car": "drive", "driving": "drive",
    "私家车": "drive", "私家车(汽油)": "drive", "私家车(柴油)": "drive",
    "私家车(电动车)": "drive", "节电": "electricity", "省电": "electricity",
    "省电1度": "electricity", "用电": "electricity_consumption",
    "用电量": "electricity_consumption", "节水": "water", "回收": "recycle",
    "垃圾分类": "recycle_sort", "植树": "plant", "绿色消费": "purchase",
}


def _text(details: Dict[str, Any], field: str) -> str:
    value = details.get(field)
    return value.strip() if isinstance(value, str) else ""


def quantify_behavior(
    behavior_type: str, amount: float, details: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Estimate an activity or avoided emissions, preserving unknown as None.

    ``electricity`` is a saving claim: it requires a period, baseline description
    and either saved_kwh or baseline_kwh + actual_kwh. ``electricity_consumption``
    means absolute kWh usage. A comparison with higher actual usage keeps a
    negative avoided amount. No self-report is promoted to verification.
    """
    amount = validate_nonnegative_amount(amount)
    if not isinstance(behavior_type, str) or not behavior_type.strip():
        raise ValueError("behavior_type must be a nonempty string")
    if details is not None and not isinstance(details, dict):
        raise ValueError("details must be an object")
    details = dict(details or {})
    raw_behavior = behavior_type.strip()
    behavior = _ALIASES.get(raw_behavior.lower(), raw_behavior.lower())
    result = {
        "behavior_type": behavior, "amount": amount,
        "actual_emission_kg": None, "avoided_emission_kg": None,
        "gas": "CO2", "unit": "kgCO2", "status": "unquantified",
        "evidence_level": "planned" if details.get("evidence_level") == "planned" else "self_reported",
        "boundary": None, "methodology": None, "factor": None,
        "missing_fields": [], "formula": None, "notes": [],
    }
    if behavior in {"walk", "bike"}:
        result.update(actual_emission_kg=0.0, status="estimated",
                      boundary=DIRECT_OPERATION_BOUNDARY,
                      methodology="普通步行/自行车的车辆直接运行阶段无能源排放",
                      missing_fields=["applicable_baseline_methodology", "baseline_activity_data"],
                      notes=["不含人体代谢、车辆制造和基础设施；骑行不含电动自行车。",
                             "直接运行零排放不等于相对基线减排量或全生命周期零排放。"])
        return result
    if behavior not in {"electricity", "electricity_consumption"}:
        if behavior in {"bus", "metro", "drive", "transit", "taxi"}:
            result["missing_fields"] = ["applicable_transport_methodology", "energy_consumption", "passenger_allocation", "baseline_activity_data"]
        else:
            result["missing_fields"] = ["applicable_methodology", "activity_data", "baseline_activity_data"]
        result["notes"] = ["仅记录行为与数量；现阶段缺适用、可追溯的核算方法，未计算碳排或减排。"]
        return result

    boundary = details.get("boundary", ELECTRICITY_CO2_BOUNDARY)
    factor = electricity_factor_for(details.get("city") or details.get("region"), boundary)
    result.update(gas=factor.gas, unit="kgCO2e" if factor.gas == "CO2e" else "kgCO2",
                  boundary=factor.boundary, methodology=factor.methodology, factor=factor.to_dict())
    if factor.geography_fallback:
        result["notes"].append("没有该地点的本口径因子，采用全国平均；记录保留地点回退状态。")
    if behavior == "electricity_consumption":
        actual = amount
        if "actual_kwh" in details and not math.isclose(
            validate_nonnegative_amount(details["actual_kwh"], "actual_kwh"), amount,
            abs_tol=1e-8,
        ):
            raise ValueError("actual_kwh conflicts with the electricity consumption amount")
        result.update(actual_emission_kg=round(actual * factor.value, 8), status="estimated",
                      formula="actual_kwh × electricity_factor", activity_kwh=actual)
        return result

    quantities = {}
    for field in ("saved_kwh", "baseline_kwh", "actual_kwh"):
        if field in details:
            quantities[field] = validate_nonnegative_amount(details[field], field)
    baseline_description = _text(details, "baseline_description")
    period = _text(details, "period")
    result.update(period=period or None, baseline_description=baseline_description or None)
    missing = []
    if not baseline_description:
        missing.append("baseline_description")
    if not period:
        missing.append("period")
    if "saved_kwh" not in quantities and not {"baseline_kwh", "actual_kwh"}.issubset(quantities):
        missing.extend([field for field in ("baseline_kwh", "actual_kwh") if field not in quantities])
    result["missing_fields"] = missing
    result["notes"].append("根据自报或计划活动量估算；不代表经核证减排量、CCER或可交易碳信用。")
    if missing:
        return result

    if {"baseline_kwh", "actual_kwh"}.issubset(quantities):
        saved = quantities["baseline_kwh"] - quantities["actual_kwh"]
        if "saved_kwh" in quantities and not math.isclose(saved, quantities["saved_kwh"], abs_tol=1e-8):
            raise ValueError("saved_kwh conflicts with baseline_kwh minus actual_kwh")
        result["actual_emission_kg"] = round(quantities["actual_kwh"] * factor.value, 8)
        result["formula"] = "(baseline_kwh − actual_kwh) × electricity_factor"
    else:
        saved = quantities["saved_kwh"]
        result["formula"] = "saved_kwh × electricity_factor"
        if "actual_kwh" in quantities:
            result["actual_emission_kg"] = round(quantities["actual_kwh"] * factor.value, 8)
    result.update(avoided_emission_kg=round(saved * factor.value, 8), status="estimated",
                  saved_kwh=saved, activity_data=quantities)
    if saved < 0:
        result["notes"].append("实际用电超过基线，负避免排放表示排放增加。")
    return result
