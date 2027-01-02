"""Shared carbon accounting. Activity data never establish verified credits.

The registry is authoritative for factors; caller-provided factors, verification
claims and calculated carbon quantities cannot override it. CO2 and lifecycle
CO2e estimates remain separate boundaries and must not be added together.
"""

from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import lru_cache
import hashlib
import json
import math
from numbers import Real
from typing import Any, Dict, List, Optional

from paths import CONFIG_DIR


ELECTRICITY_CO2_BOUNDARY = "electricity_generation_co2"
ELECTRICITY_LIFECYCLE_BOUNDARY = "electricity_lifecycle"
DIRECT_OPERATION_BOUNDARY = "direct_vehicle_operation_only"
FACTOR_VERSION_HISTORY_NOTE = "0.5306 -> 0.5302 -> 0.5089"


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


# ========== C01: 不可变版本化电力排放因子注册表、差异对比与幂等重算 ==========

def _normalize_region(region: Optional[str], registry: Dict[str, Any]) -> str:
    if region is None:
        return "全国"
    if not isinstance(region, str):
        raise ValueError("region must be a string")
    raw = region.strip()
    if not raw:
        return "全国"
    mapped = registry.get("city_to_province", {}).get(raw.lower(), raw)
    if mapped.endswith(("省", "市")):
        mapped = mapped[:-1]
    mapped = {
        "广西壮族自治区": "广西",
        "内蒙古自治区": "内蒙古",
        "新疆维吾尔自治区": "新疆",
        "宁夏回族自治区": "宁夏",
    }.get(mapped, mapped)
    return registry.get("city_to_province", {}).get(mapped.lower(), mapped)


def _lookup_version_entry(version: str, registry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    versions = registry.get("electricity_versions") or {}
    if version in versions:
        return versions[version]
    for entry in versions.values():
        if entry.get("legacy_version") == version or entry.get("factor_id") == version:
            return entry
    return None


def _build_factor_payload(
    entry: Dict[str, Any],
    region: str,
    selection_reason: str,
) -> Dict[str, Any]:
    val = entry["values"][region]
    return {
        "factor_id": entry["factor_id"],
        "version": entry["version"],
        "factor_version": entry["version"],
        "published_at": entry["published_at"],
        "reference_year": entry["reference_year"],
        "value": val,
        "factor_value": val,
        "unit": entry["unit"],
        "gas": entry["gas"],
        "boundary": entry["boundary"],
        "region": region,
        "source": entry.get("source", "生态环境部"),
        "publisher": entry.get("publisher", "生态环境部、国家统计局"),
        "source_doc": entry["source_doc"],
        "source_url": entry["source_url"],
        "source_page": entry.get("source_page", 1),
        "version_history_note": entry.get("version_history_note", FACTOR_VERSION_HISTORY_NOTE),
        "selection_reason": selection_reason,
    }


def _unknown_factor_payload(
    region: str,
    reference_year: Optional[int],
    boundary: Optional[str],
    pinned_version: Optional[str],
    selection_reason: str,
) -> Dict[str, Any]:
    return {
        "factor_id": None,
        "version": pinned_version,
        "factor_version": pinned_version,
        "published_at": None,
        "reference_year": reference_year,
        "value": None,
        "factor_value": None,
        "unit": None,
        "gas": None,
        "boundary": boundary,
        "region": region,
        "source": None,
        "publisher": None,
        "source_doc": None,
        "source_url": None,
        "source_page": None,
        "version_history_note": FACTOR_VERSION_HISTORY_NOTE,
        "selection_reason": selection_reason,
    }


def resolve_factor(
    activity: str,
    region: Optional[str] = "全国",
    reference_year: Optional[int] = None,
    boundary: str = ELECTRICITY_CO2_BOUNDARY,
    as_of: Optional[str] = None,
    pinned_version: Optional[str] = None,
) -> Dict[str, Any]:
    """按活动种类、地区、统计年、核算边界、发布时间(as_of)与锁定版本解析不可变因子。

    约束:
      - 仅支持已登记的活动与边界，未知项返回 value=None；
      - 区域缺口不静默回退至全国；
      - CO2 与 CO2e 严格分边界，绝不混用；
      - 指定 pinned_version 时精确复现历史版本。
    """
    registry = _registry()
    act = str(activity or "").strip().lower()
    norm_region = _normalize_region(region, registry)
    if act not in {"electricity", "electricity_consumption", "electricity_saving"}:
        return _unknown_factor_payload(
            norm_region, reference_year, boundary, pinned_version, "unsupported_activity"
        )

    versions = registry.get("electricity_versions") or {}
    if pinned_version is not None:
        entry = _lookup_version_entry(str(pinned_version).strip(), registry)
        if entry is None:
            return _unknown_factor_payload(
                norm_region, reference_year, boundary, pinned_version, "pinned_version_not_found"
            )
        if boundary and entry["boundary"] != boundary:
            return _unknown_factor_payload(
                norm_region, reference_year, boundary, entry["version"], "boundary_mismatch"
            )
        if reference_year is not None and entry["reference_year"] != int(reference_year):
            return _unknown_factor_payload(
                norm_region, reference_year, boundary, entry["version"], "reference_year_mismatch"
            )
        if norm_region not in entry["values"]:
            return _unknown_factor_payload(
                norm_region, reference_year, boundary, entry["version"], "region_not_available_in_pinned_version"
            )
        return _build_factor_payload(entry, norm_region, "pinned_version_exact_match")

    candidates: List[Dict[str, Any]] = []
    for entry in versions.values():
        if boundary and entry["boundary"] != boundary:
            continue
        if reference_year is not None and entry["reference_year"] != int(reference_year):
            continue
        if as_of is not None and str(entry["published_at"]) > str(as_of).strip():
            continue
        candidates.append(entry)

    if not candidates:
        return _unknown_factor_payload(
            norm_region, reference_year, boundary, None, "no_matching_factor_version"
        )

    candidates.sort(key=lambda e: (int(e["reference_year"]), str(e["published_at"]), str(e["version"])), reverse=True)
    selected = candidates[0]
    if norm_region not in selected["values"]:
        return _unknown_factor_payload(
            norm_region, selected["reference_year"], selected["boundary"], selected["version"],
            "region_not_available",
        )
    reason = "latest_version_as_of" if as_of is not None else "latest_matching_version"
    return _build_factor_payload(selected, norm_region, reason)


def compare_factor_versions(
    kwh: float,
    version_a: str,
    version_b: str,
    region: str = "全国",
) -> Dict[str, Any]:
    """对比两个已登记电力因子版本对同一用电量的核算差异，严格隔离 CO2 与 CO2e。"""
    kwh_val = validate_nonnegative_amount(kwh, "kwh")
    registry = _registry()
    norm_region = _normalize_region(region, registry)
    entry_a = _lookup_version_entry(str(version_a).strip(), registry)
    entry_b = _lookup_version_entry(str(version_b).strip(), registry)
    if entry_a is None or entry_b is None:
        raise ValueError("Unknown factor version in compare_factor_versions")
    if norm_region not in entry_a["values"] or norm_region not in entry_b["values"]:
        raise ValueError(f"Region '{norm_region}' not available in both factor versions")

    fa = _build_factor_payload(entry_a, norm_region, "comparison_version_a")
    fb = _build_factor_payload(entry_b, norm_region, "comparison_version_b")
    emission_a = round(kwh_val * fa["value"], 8)
    emission_b = round(kwh_val * fb["value"], 8)

    if fa["gas"] != fb["gas"]:
        co2_part = {fa["version"]: emission_a} if fa["gas"] == "CO2" else ({fb["version"]: emission_b} if fb["gas"] == "CO2" else None)
        co2e_part = {fa["version"]: emission_a} if fa["gas"] == "CO2e" else ({fb["version"]: emission_b} if fb["gas"] == "CO2e" else None)
        return {
            "kwh": kwh_val,
            "region": norm_region,
            "comparable": False,
            "gas_a": fa["gas"],
            "gas_b": fb["gas"],
            "version_a": fa,
            "version_b": fb,
            "emission_a_kg": emission_a,
            "emission_b_kg": emission_b,
            "delta_kg": None,
            "abs_delta_kg": None,
            "co2_kg": co2_part,
            "co2e_kg": co2e_part,
            "version_history_note": FACTOR_VERSION_HISTORY_NOTE,
            "warning": "CO2 and CO2e boundaries are strictly separate and cannot be subtracted or merged.",
        }

    delta = round(emission_b - emission_a, 8)
    return {
        "kwh": kwh_val,
        "region": norm_region,
        "comparable": True,
        "gas": fa["gas"],
        "version_a": fa,
        "version_b": fb,
        "emission_a_kg": emission_a,
        "emission_b_kg": emission_b,
        "delta_kg": delta,
        "abs_delta_kg": round(abs(delta), 8),
        "co2_kg": {fa["version"]: emission_a, fb["version"]: emission_b} if fa["gas"] == "CO2" else None,
        "co2e_kg": {fa["version"]: emission_a, fb["version"]: emission_b} if fa["gas"] == "CO2e" else None,
        "version_history_note": FACTOR_VERSION_HISTORY_NOTE,
    }


@dataclass(frozen=True)
class FactorReceipt:
    """不可变碳核算回执，锁定因子版本、来源与摘要，防止历史数据静默漂移。"""
    receipt_id: str
    bill_id: str
    kwh: float
    region: str
    reference_year: int
    boundary: str
    gas: str
    factor_id: str
    factor_version: str
    factor_value: float
    emission_kg: float
    source: str
    source_doc: str
    source_url: str
    version_history_note: str
    digest: str
    supersedes_receipt_id: Optional[str] = None
    idempotency_key: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _compute_receipt_digest(
    bill_id: str,
    kwh: float,
    region: str,
    reference_year: int,
    boundary: str,
    factor_version: str,
    factor_value: float,
    emission_kg: float,
) -> str:
    payload = json.dumps(
        {
            "bill_id": bill_id,
            "kwh": kwh,
            "region": region,
            "reference_year": reference_year,
            "boundary": boundary,
            "factor_version": factor_version,
            "factor_value": factor_value,
            "emission_kg": emission_kg,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_factor_receipt(
    bill_id: str,
    kwh: float,
    pinned_version: str,
    region: str = "全国",
    boundary: str = ELECTRICITY_CO2_BOUNDARY,
    supersedes_receipt_id: Optional[str] = None,
    idempotency_key: Optional[str] = None,
    receipt_id: Optional[str] = None,
) -> FactorReceipt:
    """按锁定版本生成不可变核算回执。"""
    kwh_val = validate_nonnegative_amount(kwh, "kwh")
    factor = resolve_factor(
        activity="electricity",
        region=region,
        boundary=boundary,
        pinned_version=pinned_version,
    )
    if factor["value"] is None:
        raise ValueError(f"Cannot resolve factor for receipt: {factor['selection_reason']}")
    emission_kg = round(kwh_val * factor["value"], 8)
    digest = _compute_receipt_digest(
        bill_id=bill_id,
        kwh=kwh_val,
        region=factor["region"],
        reference_year=factor["reference_year"],
        boundary=factor["boundary"],
        factor_version=factor["factor_version"],
        factor_value=factor["factor_value"],
        emission_kg=emission_kg,
    )
    rid = receipt_id or f"rcpt-{digest[:12]}"
    return FactorReceipt(
        receipt_id=rid,
        bill_id=bill_id,
        kwh=kwh_val,
        region=factor["region"],
        reference_year=factor["reference_year"],
        boundary=factor["boundary"],
        gas=factor["gas"],
        factor_id=factor["factor_id"],
        factor_version=factor["factor_version"],
        factor_value=factor["factor_value"],
        emission_kg=emission_kg,
        source=factor["source"],
        source_doc=factor["source_doc"],
        source_url=factor["source_url"],
        version_history_note=factor["version_history_note"],
        digest=digest,
        supersedes_receipt_id=supersedes_receipt_id,
        idempotency_key=idempotency_key,
    )


class VersionedEmissionLedger:
    """不可变历史回执与幂等显式重算账本（用于 CE-8.2 防漂移与幂等对账）。"""

    def __init__(self) -> None:
        self._receipts: Dict[str, FactorReceipt] = {}
        self._idempotency_index: Dict[str, str] = {}
        self._order: List[str] = []

    def record_original(
        self,
        bill_id: str,
        kwh: float,
        pinned_version: str,
        region: str = "全国",
        boundary: str = ELECTRICITY_CO2_BOUNDARY,
        idempotency_key: Optional[str] = None,
    ) -> FactorReceipt:
        receipt = build_factor_receipt(
            bill_id=bill_id,
            kwh=kwh,
            pinned_version=pinned_version,
            region=region,
            boundary=boundary,
            idempotency_key=idempotency_key,
        )
        if idempotency_key is not None and idempotency_key in self._idempotency_index:
            existing = self._receipts[self._idempotency_index[idempotency_key]]
            if existing.digest != receipt.digest:
                raise ValueError("Idempotency key conflict with different payload")
            return existing
        self._receipts[receipt.receipt_id] = receipt
        self._order.append(receipt.receipt_id)
        if idempotency_key is not None:
            self._idempotency_index[idempotency_key] = receipt.receipt_id
        return receipt

    def recalculate(
        self,
        original_receipt_id: str,
        target_version: str,
        idempotency_key: str,
    ) -> FactorReceipt:
        if original_receipt_id not in self._receipts:
            raise KeyError(f"Unknown receipt_id: {original_receipt_id}")
        if not idempotency_key or not isinstance(idempotency_key, str):
            raise ValueError("idempotency_key is required for explicit recalculation")
        orig = self._receipts[original_receipt_id]
        candidate = build_factor_receipt(
            bill_id=orig.bill_id,
            kwh=orig.kwh,
            pinned_version=target_version,
            region=orig.region,
            boundary=orig.boundary,
            supersedes_receipt_id=orig.receipt_id,
            idempotency_key=idempotency_key,
        )
        if idempotency_key in self._idempotency_index:
            existing = self._receipts[self._idempotency_index[idempotency_key]]
            if existing.digest != candidate.digest or existing.supersedes_receipt_id != candidate.supersedes_receipt_id:
                raise ValueError("Idempotency key conflict with different recalculation parameters")
            return existing
        self._receipts[candidate.receipt_id] = candidate
        self._order.append(candidate.receipt_id)
        self._idempotency_index[idempotency_key] = candidate.receipt_id
        return candidate

    def get_receipt(self, receipt_id: str) -> FactorReceipt:
        return self._receipts[receipt_id]

    def replay_receipt(self, receipt_id: str) -> FactorReceipt:
        """按锁定版本重新核算历史回执，验证数值与摘要严格不变。"""
        stored = self._receipts[receipt_id]
        return build_factor_receipt(
            bill_id=stored.bill_id,
            kwh=stored.kwh,
            pinned_version=stored.factor_version,
            region=stored.region,
            boundary=stored.boundary,
            supersedes_receipt_id=stored.supersedes_receipt_id,
            idempotency_key=stored.idempotency_key,
            receipt_id=stored.receipt_id,
        )

    def compare_with_version(self, receipt_id: str, target_version: str) -> Dict[str, Any]:
        """只读版本对比：不新增记录，也不污染原历史回执。"""
        stored = self._receipts[receipt_id]
        return compare_factor_versions(
            kwh=stored.kwh,
            version_a=stored.factor_version,
            version_b=target_version,
            region=stored.region,
        )

    def linked_records(self, original_receipt_id: str) -> List[FactorReceipt]:
        return [
            self._receipts[rid]
            for rid in self._order
            if self._receipts[rid].supersedes_receipt_id == original_receipt_id
        ]

    def all_receipts(self) -> List[FactorReceipt]:
        return [self._receipts[rid] for rid in self._order]
