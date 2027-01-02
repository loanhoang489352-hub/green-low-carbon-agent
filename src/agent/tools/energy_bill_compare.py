"""B02: Two-period energy bill comparison with price/volume decomposition and version-pinned CO2 receipts.

Builds on:
- ``agent.energy.baseline_contracts`` (BillPeriod, compare_bill_periods)
- ``carbon.accounting`` (resolve_factor, build_factor_receipt, ELECTRICITY_CO2_BOUNDARY)

Enforces research/delivery invariants:
- Different period lengths normalize via daily average (310/31 vs 280/28 -> total_delta=-30, daily_delta=0.0,
  comparison_status="descriptive_only", saving_estimate=None).
- Zero baseline (previous.energy_kwh == 0) -> pct_change=None (never divide by zero).
- Unknown or invalid billing period (missing start/end or days <= 0) -> no daily normalization
  (daily_delta_kwh=None, comparison_status="period_unknown").
- Price/volume decomposition when full tariff is supplied:
    volume_effect = C(p0, q1) - C(p0, q0)
    price_effect  = C(p1, q1) - C(p0, q1)
  plus unexplained_amount_cny when billed amount differs or tariff/TOU is incomplete (never back-solve).
- Abnormal load fluctuation diagnostic when daily average changes > 35%.
- Immutable version-pinned factor_receipt from carbon.accounting.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import math
from numbers import Real
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from agent.energy.baseline_contracts import (
    BillPeriod,
    VALID_MEASUREMENT_SCOPES,
    VALID_READ_TYPES,
    compare_bill_periods,
)
from agent.tools.base import BaseTool, ToolResult
from carbon.accounting import (
    ELECTRICITY_CO2_BOUNDARY,
    build_factor_receipt,
    resolve_factor,
)


ABNORMAL_LOAD_THRESHOLD = 0.35
DEFAULT_CONFIDENCE_THRESHOLD = 0.90


def _sanitize_accounting_fields(
    raw: Mapping[str, Any],
    confidence_threshold: float,
) -> Dict[str, Any]:
    """Null out low-confidence or ambiguous accounting fields; never back-solve."""
    raw_conf = raw.get("field_confidences")
    conf: Dict[str, float] = {}
    if isinstance(raw_conf, Mapping):
        for k, v in raw_conf.items():
            if _is_finite_number(v):
                conf[str(k)] = float(v)
    ambiguous = set(str(x) for x in (raw.get("ambiguous_fields") or []) if isinstance(x, str))

    def _keep(key: str, val: Any, aliases: Tuple[str, ...] = ()) -> Any:
        keys = (key, *aliases)
        if any(k in ambiguous for k in keys):
            return None
        for k in keys:
            if k in conf and conf[k] < confidence_threshold:
                return None
        return float(val) if _is_finite_number(val) else None

    peak_kwh = _keep("peak_kwh", raw.get("peak_kwh"))
    valley_kwh = _keep("valley_kwh", raw.get("valley_kwh", raw.get("offpeak_kwh")), ("offpeak_kwh",))
    start_reading = _keep("start_reading", raw.get("start_reading"))
    end_reading = _keep("end_reading", raw.get("end_reading"))
    energy_kwh = _keep("energy_kwh", raw.get("energy_kwh", raw.get("monthly_kwh")), ("monthly_kwh",))
    billed = _keep(
        "billed_amount_cny",
        raw.get("billed_amount_cny", raw.get("monthly_electricity_bill")),
        ("monthly_electricity_bill",),
    )

    tou_available = peak_kwh is not None and valley_kwh is not None
    if tou_available and energy_kwh is not None and str(raw.get("measurement_scope") or "grid_import") != "net_meter":
        if peak_kwh + valley_kwh > energy_kwh + 1e-6:
            tou_available = False
            peak_kwh = None
            valley_kwh = None

    return {
        "energy_kwh": energy_kwh,
        "billed_amount_cny": billed,
        "peak_kwh": peak_kwh,
        "valley_kwh": valley_kwh,
        "start_reading": start_reading,
        "end_reading": end_reading,
        "tou_accounting_available": tou_available,
    }


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    return math.isfinite(float(value))


def _normalize_region_arg(region: Optional[str]) -> str:
    if region is None:
        return "全国"
    if not isinstance(region, str):
        raise ValueError("region must be a string")
    raw = region.strip()
    if not raw or raw.lower() in {"national", "china", "cn", "全国"}:
        return "全国"
    return raw


def _parse_iso_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    norm = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        if "T" in norm or " " in norm:
            return datetime.fromisoformat(norm)
        d = date.fromisoformat(norm)
        return datetime(d.year, d.month, d.day)
    except ValueError:
        return None


def _extract_raw_dict(period: Union[BillPeriod, Mapping[str, Any]]) -> Dict[str, Any]:
    if isinstance(period, BillPeriod):
        return period.to_dict()
    if not isinstance(period, Mapping):
        raise TypeError("Bill period must be a BillPeriod instance or a mapping")
    data = dict(period)
    if "energy_kwh" not in data and "monthly_kwh" in data:
        data["energy_kwh"] = data["monthly_kwh"]
    if "billed_amount_cny" not in data and "monthly_electricity_bill" in data:
        data["billed_amount_cny"] = data["monthly_electricity_bill"]
    if "valley_kwh" not in data and "offpeak_kwh" in data:
        data["valley_kwh"] = data["offpeak_kwh"]
    return data


def _coerce_bill_period(
    period: Union[BillPeriod, Mapping[str, Any]],
    label: str,
) -> Tuple[Optional[BillPeriod], Optional[str], Dict[str, Any]]:
    """Coerce mapping/BillPeriod into BillPeriod or return a structured failure code."""
    if isinstance(period, BillPeriod):
        return period, None, period.to_dict()

    raw = _extract_raw_dict(period)
    start_raw = raw.get("start")
    end_raw = raw.get("end")
    start_dt = _parse_iso_dt(start_raw)
    end_dt = _parse_iso_dt(end_raw)
    if start_dt is None or end_dt is None:
        days_raw = raw.get("days")
        if _is_finite_number(days_raw) and float(days_raw) > 0:
            days = int(round(float(days_raw)))
            if days <= 0:
                return None, "invalid_period_days", raw
            anchor = date(2026, 6, 1)
            if label == "previous":
                synth_end = anchor
                synth_start = anchor - timedelta(days=days)
            else:
                synth_start = anchor
                synth_end = anchor + timedelta(days=days)
            start_raw = synth_start.isoformat()
            end_raw = synth_end.isoformat()
            start_dt = datetime(synth_start.year, synth_start.month, synth_start.day)
            end_dt = datetime(synth_end.year, synth_end.month, synth_end.day)
        else:
            return None, "period_unknown", raw
    else:
        days = int((end_dt - start_dt).total_seconds() // 86400)
        if end_dt <= start_dt or days <= 0:
            return None, "invalid_period_days", raw

    energy = raw.get("energy_kwh")
    if not _is_finite_number(energy):
        return None, f"{label}_energy_missing", raw
    energy_val = float(energy)

    scope = str(raw.get("measurement_scope") or "grid_import").strip()
    if scope not in VALID_MEASUREMENT_SCOPES:
        return None, f"{label}_invalid_measurement_scope", raw
    if scope != "net_meter" and energy_val < 0:
        return None, f"{label}_negative_energy", raw

    read_type = str(raw.get("read_type") or "actual").strip()
    if read_type == "unknown":
        read_type = "actual"
    if read_type not in VALID_READ_TYPES:
        return None, f"{label}_invalid_read_type", raw

    peak = raw.get("peak_kwh")
    valley = raw.get("valley_kwh")
    if peak is not None and not _is_finite_number(peak):
        return None, f"{label}_invalid_peak_kwh", raw
    if valley is not None and not _is_finite_number(valley):
        return None, f"{label}_invalid_valley_kwh", raw
    if peak is not None and valley is not None and scope != "net_meter":
        if float(peak) + float(valley) > energy_val + 1e-6:
            return None, "tou_exceeds_total", raw

    billed = raw.get("billed_amount_cny")
    if billed is not None and not _is_finite_number(billed):
        return None, f"{label}_invalid_billed_amount", raw

    meter_alias = str(raw.get("meter_alias") or "meter-default").strip()
    timezone = str(raw.get("timezone") or "Asia/Shanghai").strip()
    source = str(raw.get("source") or "manual").strip()
    revision = raw.get("revision", 1)
    if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
        revision = 1

    bp = BillPeriod(
        meter_alias=meter_alias,
        start=str(start_raw).strip(),
        end=str(end_raw).strip(),
        timezone=timezone,
        measurement_scope=scope,
        read_type=read_type,
        energy_kwh=energy_val,
        source=source,
        revision=revision,
        billed_amount_cny=float(billed) if billed is not None else None,
        peak_kwh=float(peak) if peak is not None else None,
        valley_kwh=float(valley) if valley is not None else None,
    )
    return bp, None, raw


def _compute_tariff_cost(tariff: Mapping[str, Any], bp: BillPeriod) -> Tuple[Optional[float], Optional[str]]:
    """Evaluate C(p, q) under a complete tariff specification. Never back-solve."""
    if not isinstance(tariff, Mapping):
        return None, "tariff_missing"

    fixed_fee = tariff.get("fixed_fee", 0.0)
    if not _is_finite_number(fixed_fee) or float(fixed_fee) < 0:
        return None, "invalid_tariff_fixed_fee"
    fixed_val = float(fixed_fee)

    # Tiered tariff schedule: [{"up_to": 200, "rate": 0.5}, {"up_to": None, "rate": 0.6}]
    if "tiers" in tariff and tariff["tiers"] is not None:
        tiers = tariff["tiers"]
        if not isinstance(tiers, list) or not tiers:
            return None, "tariff_incomplete"
        remaining = bp.energy_kwh
        prev_cap = 0.0
        total_cost = fixed_val
        for tier in tiers:
            if not isinstance(tier, Mapping) or not _is_finite_number(tier.get("rate")):
                return None, "tariff_incomplete"
            rate = float(tier["rate"])
            if rate < 0:
                return None, "tariff_incomplete"
            up_to = tier.get("up_to")
            if up_to is None:
                total_cost += max(remaining, 0.0) * rate
                remaining = 0.0
                break
            if not _is_finite_number(up_to) or float(up_to) <= prev_cap:
                return None, "tariff_incomplete"
            band = float(up_to) - prev_cap
            used = min(max(remaining, 0.0), band)
            total_cost += used * rate
            remaining -= used
            prev_cap = float(up_to)
        if remaining > 1e-9:
            return None, "tariff_tiers_uncovered"
        return round(total_cost, 6), None

    # TOU tariff: peak_rate & valley_rate
    has_peak_rate = "peak_rate" in tariff and tariff["peak_rate"] is not None
    has_valley_rate = "valley_rate" in tariff and tariff["valley_rate"] is not None
    if has_peak_rate or has_valley_rate:
        if not (has_peak_rate and has_valley_rate):
            return None, "tariff_incomplete"
        if not (_is_finite_number(tariff["peak_rate"]) and _is_finite_number(tariff["valley_rate"])):
            return None, "tariff_incomplete"
        peak_rate = float(tariff["peak_rate"])
        valley_rate = float(tariff["valley_rate"])
        if peak_rate < 0 or valley_rate < 0:
            return None, "tariff_incomplete"
        if bp.peak_kwh is None or bp.valley_kwh is None:
            return None, "tou_breakdown_incomplete"
        normal_kwh = round(bp.energy_kwh - bp.peak_kwh - bp.valley_kwh, 6)
        if normal_kwh < -1e-6:
            return None, "tou_exceeds_total"
        normal_cost = 0.0
        if normal_kwh > 1e-6:
            normal_rate_raw = tariff.get("normal_rate", tariff.get("flat_rate"))
            if not _is_finite_number(normal_rate_raw) or float(normal_rate_raw) < 0:
                return None, "tariff_normal_rate_missing"
            normal_cost = normal_kwh * float(normal_rate_raw)
        cost = bp.peak_kwh * peak_rate + bp.valley_kwh * valley_rate + normal_cost + fixed_val
        return round(cost, 6), None

    # Flat tariff: flat_rate / unit_price
    flat_raw = tariff.get("flat_rate", tariff.get("unit_price"))
    if flat_raw is not None:
        if not _is_finite_number(flat_raw) or float(flat_raw) < 0:
            return None, "tariff_incomplete"
        return round(bp.energy_kwh * float(flat_raw) + fixed_val, 6), None

    return None, "tariff_incomplete"


def _decompose_price_volume(
    previous: BillPeriod,
    current: BillPeriod,
    tariff_ref: Optional[Union[str, Mapping[str, Any]]],
    cost_delta_cny: Optional[float],
) -> Dict[str, Any]:
    """Compute C(p0,q1)-C(p0,q0) volume effect and C(p1,q1)-C(p0,q1) price effect.

    Never back-solves missing tariffs or missing TOU splits; leaves residual in
    ``unexplained_amount_cny``.
    """
    if not isinstance(tariff_ref, Mapping):
        return {
            "status": "tariff_not_provided",
            "volume_effect_cny": None,
            "price_effect_cny": None,
            "modeled_cost_delta_cny": None,
            "billed_cost_delta_cny": cost_delta_cny,
            "unexplained_amount_cny": cost_delta_cny,
            "missing_reason": "tariff_schedule_not_provided",
        }

    p0 = tariff_ref.get("previous") if "previous" in tariff_ref else tariff_ref
    p1 = tariff_ref.get("current") if "current" in tariff_ref else tariff_ref
    if not isinstance(p0, Mapping) or not isinstance(p1, Mapping):
        return {
            "status": "tariff_incomplete",
            "volume_effect_cny": None,
            "price_effect_cny": None,
            "modeled_cost_delta_cny": None,
            "billed_cost_delta_cny": cost_delta_cny,
            "unexplained_amount_cny": cost_delta_cny,
            "missing_reason": "tariff_incomplete",
        }

    c_p0_q0, err0 = _compute_tariff_cost(p0, previous)
    c_p0_q1, err1 = _compute_tariff_cost(p0, current)
    c_p1_q1, err2 = _compute_tariff_cost(p1, current)
    err = err0 or err1 or err2
    if err is not None or c_p0_q0 is None or c_p0_q1 is None or c_p1_q1 is None:
        return {
            "status": "incomplete",
            "volume_effect_cny": None,
            "price_effect_cny": None,
            "modeled_cost_delta_cny": None,
            "billed_cost_delta_cny": cost_delta_cny,
            "unexplained_amount_cny": cost_delta_cny,
            "missing_reason": err or "tariff_incomplete",
        }

    volume_effect = round(c_p0_q1 - c_p0_q0, 4)
    price_effect = round(c_p1_q1 - c_p0_q1, 4)
    modeled_delta = round(c_p1_q1 - c_p0_q0, 4)
    unexplained = (
        None if cost_delta_cny is None else round(cost_delta_cny - modeled_delta, 4)
    )
    return {
        "status": "decomposed",
        "c_p0_q0_cny": round(c_p0_q0, 4),
        "c_p0_q1_cny": round(c_p0_q1, 4),
        "c_p1_q1_cny": round(c_p1_q1, 4),
        "volume_effect_cny": volume_effect,
        "price_effect_cny": price_effect,
        "modeled_cost_delta_cny": modeled_delta,
        "billed_cost_delta_cny": cost_delta_cny,
        "unexplained_amount_cny": unexplained,
        "missing_reason": None,
    }


def _resolve_and_bind_factor_receipt(
    *,
    previous_kwh: Optional[float],
    current_kwh: Optional[float],
    previous_id: str,
    current_id: str,
    region: str,
    reference_year: int,
    pinned_factor_version: Optional[str],
) -> Tuple[Dict[str, Any], Optional[float], Optional[float]]:
    norm_region = _normalize_region_arg(region)
    factor = resolve_factor(
        activity="electricity",
        region=norm_region,
        reference_year=None if pinned_factor_version is not None else reference_year,
        boundary=ELECTRICITY_CO2_BOUNDARY,
        pinned_version=pinned_factor_version,
    )
    if factor["value"] is None:
        receipt_summary = {
            "factor_id": None,
            "factor_version": factor["factor_version"],
            "factor_value": None,
            "unit": None,
            "gas": None,
            "boundary": factor["boundary"],
            "region": factor["region"],
            "reference_year": factor["reference_year"],
            "source": None,
            "source_doc": None,
            "source_url": None,
            "version_history_note": factor["version_history_note"],
            "selection_reason": factor["selection_reason"],
            "previous_receipt": None,
            "current_receipt": None,
        }
        return receipt_summary, None, None

    pinned = factor["factor_version"]
    prev_receipt = (
        build_factor_receipt(
            bill_id=previous_id,
            kwh=previous_kwh,
            pinned_version=pinned,
            region=factor["region"],
            boundary=factor["boundary"],
        )
        if previous_kwh is not None and previous_kwh >= 0
        else None
    )
    curr_receipt = (
        build_factor_receipt(
            bill_id=current_id,
            kwh=current_kwh,
            pinned_version=pinned,
            region=factor["region"],
            boundary=factor["boundary"],
        )
        if current_kwh is not None and current_kwh >= 0
        else None
    )
    receipt_summary = {
        "factor_id": factor["factor_id"],
        "factor_version": factor["factor_version"],
        "factor_value": factor["factor_value"],
        "unit": factor["unit"],
        "gas": factor["gas"],
        "boundary": factor["boundary"],
        "region": factor["region"],
        "reference_year": factor["reference_year"],
        "source": factor["source"],
        "source_doc": factor["source_doc"],
        "source_url": factor["source_url"],
        "version_history_note": factor["version_history_note"],
        "selection_reason": factor["selection_reason"],
        "previous_receipt": prev_receipt.to_dict() if prev_receipt else None,
        "current_receipt": curr_receipt.to_dict() if curr_receipt else None,
    }
    prev_co2 = prev_receipt.emission_kg if prev_receipt else None
    curr_co2 = curr_receipt.emission_kg if curr_receipt else None
    return receipt_summary, prev_co2, curr_co2


def _build_summary_text(
    *,
    status: str,
    days: List[Optional[int]],
    total_delta_kwh: Optional[float],
    daily_delta_kwh: Optional[float],
    daily_prev: Optional[float],
    daily_curr: Optional[float],
    abnormal_load: bool,
) -> str:
    if status == "period_unknown":
        return "账期起止日期缺失或无效，无法进行日均归一化与两期对照，请先核对抄表周期。"
    if status == "not_comparable":
        return "两期账单口径、表计或周期存在冲突，当前不可直接比较。"
    if total_delta_kwh is None:
        return "缺少电量数据，无法生成两期对比结论。"
    delta_dir = "少用" if total_delta_kwh < 0 else ("多用" if total_delta_kwh > 0 else "持平")
    parts = [f"本期{delta_dir} {abs(total_delta_kwh):g} 度"]
    if days[0] is not None and days[1] is not None and days[0] != days[1]:
        day_diff = days[1] - days[0]
        day_dir = "少了" if day_diff < 0 else "多了"
        parts[0] += f"，账期也{day_dir} {abs(day_diff)} 天"
    parts[0] += "。"
    if daily_delta_kwh is not None and daily_prev is not None and daily_curr is not None:
        if math.isclose(daily_delta_kwh, 0.0, abs_tol=1e-9):
            parts.append(f"两期日均都是 {daily_curr:g} 度。")
        else:
            parts.append(f"日均用电由 {daily_prev:.2f} 度变为 {daily_curr:.2f} 度（差值 {daily_delta_kwh:+.2f} 度/天）。")
    if abnormal_load:
        parts.append("日均负荷波动超过 35%，建议排查季节变化、大功率设备启停或异常耗电。")
    parts.append("当前还不能判断节能措施的效果。")
    return "".join(parts)


def compare_energy_bills(
    previous: Union[BillPeriod, Mapping[str, Any]],
    current: Union[BillPeriod, Mapping[str, Any]],
    *,
    tariff_ref: Optional[Union[str, Mapping[str, Any]]] = None,
    region: str = "national",
    reference_year: int = 2024,
    pinned_factor_version: Optional[str] = None,
    confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
) -> Dict[str, Any]:
    """Compare two electricity bill periods with strict M1 accounting invariants."""
    prev_raw_in = _extract_raw_dict(previous)
    curr_raw_in = _extract_raw_dict(current)
    prev_accounting = _sanitize_accounting_fields(prev_raw_in, confidence_threshold)
    curr_accounting = _sanitize_accounting_fields(curr_raw_in, confidence_threshold)
    tou_accounting_available = bool(
        prev_accounting["tou_accounting_available"]
        and curr_accounting["tou_accounting_available"]
    )

    # Apply sanitized TOU fields to dict copies before constructing BillPeriod so
    # low-confidence peak/valley values never leak into tariff decomposition.
    prev_for_coerce: Union[BillPeriod, Mapping[str, Any]] = previous
    curr_for_coerce: Union[BillPeriod, Mapping[str, Any]] = current
    if not isinstance(previous, BillPeriod):
        prev_for_coerce = dict(prev_raw_in)
        if prev_accounting["peak_kwh"] is None:
            prev_for_coerce["peak_kwh"] = None
        if prev_accounting["valley_kwh"] is None:
            prev_for_coerce["valley_kwh"] = None
            prev_for_coerce.pop("offpeak_kwh", None)
    if not isinstance(current, BillPeriod):
        curr_for_coerce = dict(curr_raw_in)
        if curr_accounting["peak_kwh"] is None:
            curr_for_coerce["peak_kwh"] = None
        if curr_accounting["valley_kwh"] is None:
            curr_for_coerce["valley_kwh"] = None
            curr_for_coerce.pop("offpeak_kwh", None)

    prev_bp, prev_err, prev_raw = _coerce_bill_period(prev_for_coerce, "previous")
    curr_bp, curr_err, curr_raw = _coerce_bill_period(curr_for_coerce, "current")

    prev_kwh_raw = float(prev_raw["energy_kwh"]) if _is_finite_number(prev_raw.get("energy_kwh")) else None
    curr_kwh_raw = float(curr_raw["energy_kwh"]) if _is_finite_number(curr_raw.get("energy_kwh")) else None
    prev_id = f"{prev_raw.get('meter_alias', 'meter-default')}:{prev_raw.get('start', 'unknown')}..{prev_raw.get('end', 'unknown')}"
    curr_id = f"{curr_raw.get('meter_alias', 'meter-default')}:{curr_raw.get('start', 'unknown')}..{curr_raw.get('end', 'unknown')}"

    factor_receipt, prev_co2_kg, curr_co2_kg = _resolve_and_bind_factor_receipt(
        previous_kwh=prev_kwh_raw,
        current_kwh=curr_kwh_raw,
        previous_id=prev_id,
        current_id=curr_id,
        region=region,
        reference_year=reference_year,
        pinned_factor_version=pinned_factor_version,
    )

    if prev_err in {"period_unknown", "invalid_period_days"} or curr_err in {"period_unknown", "invalid_period_days"}:
        missing = ["billing_period", "baseline_history"]
        if prev_raw.get("billed_amount_cny") is None or curr_raw.get("billed_amount_cny") is None:
            missing.insert(0, "billed_amount")
        if factor_receipt["factor_value"] is None:
            missing.append("emission_factor")
        reasons = ["period_unknown"]
        if prev_err == "invalid_period_days" or curr_err == "invalid_period_days":
            reasons.append("invalid_period_days")
        total_delta = (
            round(curr_kwh_raw - prev_kwh_raw, 6)
            if prev_kwh_raw is not None and curr_kwh_raw is not None
            else None
        )
        pct_change = (
            None
            if prev_kwh_raw is None or curr_kwh_raw is None or prev_kwh_raw == 0
            else round((curr_kwh_raw - prev_kwh_raw) / prev_kwh_raw, 6)
        )
        billed_prev = float(prev_raw["billed_amount_cny"]) if _is_finite_number(prev_raw.get("billed_amount_cny")) else None
        billed_curr = float(curr_raw["billed_amount_cny"]) if _is_finite_number(curr_raw.get("billed_amount_cny")) else None
        cost_delta = None if billed_prev is None or billed_curr is None else round(billed_curr - billed_prev, 2)
        days_list = [
            prev_bp.days if prev_bp is not None else None,
            curr_bp.days if curr_bp is not None else None,
        ]
        return {
            "comparison_status": "period_unknown",
            "days": days_list,
            "total_delta_kwh": total_delta,
            "daily_delta_kwh": None,
            "daily_avg_kwh": [None, None],
            "pct_change": pct_change,
            "daily_pct_change": None,
            "daily_change_rate": None,
            "cost_delta_cny": cost_delta,
            "saving_estimate": None,
            "volume_effect_cny": None,
            "price_effect_cny": None,
            "unexplained_amount_cny": cost_delta,
            "cost_decomposition": {
                "status": "period_unknown",
                "volume_effect_cny": None,
                "price_effect_cny": None,
                "modeled_cost_delta_cny": None,
                "billed_cost_delta_cny": cost_delta,
                "unexplained_amount_cny": cost_delta,
                "missing_reason": "period_unknown",
            },
            "abnormal_load_fluctuation": False,
            "abnormal_fluctuation_alerts": 0,
            "confidence_threshold": confidence_threshold,
            "tou_accounting_available": tou_accounting_available,
            "previous_accounting": prev_accounting,
            "current_accounting": curr_accounting,
            "factor_receipt": factor_receipt,
            "previous_co2_kg": prev_co2_kg,
            "current_co2_kg": curr_co2_kg,
            "co2_delta_kg": None,
            "daily_co2_delta_kg": None,
            "tariff_ref": tariff_ref,
            "missing": list(dict.fromkeys(missing)),
            "reasons": list(dict.fromkeys(reasons)),
            "summary": _build_summary_text(
                status="period_unknown",
                days=days_list,
                total_delta_kwh=total_delta,
                daily_delta_kwh=None,
                daily_prev=None,
                daily_curr=None,
                abnormal_load=False,
            ),
        }

    if prev_err is not None or curr_err is not None or prev_bp is None or curr_bp is None:
        reasons = [r for r in (prev_err, curr_err) if r is not None]
        return {
            "comparison_status": "not_comparable",
            "days": [
                prev_bp.days if prev_bp is not None else None,
                curr_bp.days if curr_bp is not None else None,
            ],
            "total_delta_kwh": None,
            "daily_delta_kwh": None,
            "daily_avg_kwh": [None, None],
            "pct_change": None,
            "daily_pct_change": None,
            "daily_change_rate": None,
            "cost_delta_cny": None,
            "saving_estimate": None,
            "volume_effect_cny": None,
            "price_effect_cny": None,
            "unexplained_amount_cny": None,
            "cost_decomposition": {
                "status": "not_comparable",
                "volume_effect_cny": None,
                "price_effect_cny": None,
                "modeled_cost_delta_cny": None,
                "billed_cost_delta_cny": None,
                "unexplained_amount_cny": None,
                "missing_reason": reasons[0] if reasons else "invalid_input",
            },
            "abnormal_load_fluctuation": False,
            "abnormal_fluctuation_alerts": 0,
            "confidence_threshold": confidence_threshold,
            "tou_accounting_available": False,
            "previous_accounting": prev_accounting,
            "current_accounting": curr_accounting,
            "factor_receipt": factor_receipt,
            "previous_co2_kg": prev_co2_kg,
            "current_co2_kg": curr_co2_kg,
            "co2_delta_kg": None,
            "daily_co2_delta_kg": None,
            "tariff_ref": tariff_ref,
            "missing": ["valid_bill_period", "baseline_history"],
            "reasons": reasons,
            "summary": _build_summary_text(
                status="not_comparable",
                days=[None, None],
                total_delta_kwh=None,
                daily_delta_kwh=None,
                daily_prev=None,
                daily_curr=None,
                abnormal_load=False,
            ),
        }

    tariff_label = tariff_ref if isinstance(tariff_ref, str) else (
        str(tariff_ref.get("name") or tariff_ref.get("tariff_id"))
        if isinstance(tariff_ref, Mapping) and (tariff_ref.get("name") or tariff_ref.get("tariff_id"))
        else None
    )
    base = compare_bill_periods(prev_bp, curr_bp, tariff_ref=tariff_label)

    missing = list(base["missing"])
    reasons = list(base["reasons"])
    if factor_receipt["factor_value"] is None:
        missing.append("emission_factor")

    if base["comparison_status"] == "not_comparable":
        return {
            **base,
            "daily_avg_kwh": [None, None],
            "daily_pct_change": None,
            "daily_change_rate": None,
            "volume_effect_cny": None,
            "price_effect_cny": None,
            "unexplained_amount_cny": None,
            "cost_decomposition": {
                "status": "not_comparable",
                "volume_effect_cny": None,
                "price_effect_cny": None,
                "modeled_cost_delta_cny": None,
                "billed_cost_delta_cny": None,
                "unexplained_amount_cny": None,
                "missing_reason": "not_comparable",
            },
            "abnormal_load_fluctuation": False,
            "abnormal_fluctuation_alerts": 0,
            "confidence_threshold": confidence_threshold,
            "tou_accounting_available": False,
            "previous_accounting": prev_accounting,
            "current_accounting": curr_accounting,
            "factor_receipt": factor_receipt,
            "previous_co2_kg": prev_co2_kg,
            "current_co2_kg": curr_co2_kg,
            "co2_delta_kg": None,
            "daily_co2_delta_kg": None,
            "missing": list(dict.fromkeys(missing)),
            "reasons": list(dict.fromkeys(reasons)),
            "summary": _build_summary_text(
                status="not_comparable",
                days=base["days"],
                total_delta_kwh=None,
                daily_delta_kwh=None,
                daily_prev=None,
                daily_curr=None,
                abnormal_load=False,
            ),
        }

    daily_prev = round(prev_bp.energy_kwh / prev_bp.days, 6)
    daily_curr = round(curr_bp.energy_kwh / curr_bp.days, 6)
    daily_pct_change: Optional[float] = (
        None
        if daily_prev == 0
        else round((daily_curr - daily_prev) / daily_prev, 6)
    )
    abnormal_load = (
        daily_pct_change is not None and abs(daily_pct_change) > ABNORMAL_LOAD_THRESHOLD
    )
    if abnormal_load:
        reasons.append("abnormal_load_fluctuation")

    decomposition = _decompose_price_volume(
        prev_bp, curr_bp, tariff_ref, base["cost_delta_cny"]
    )
    if decomposition["status"] != "decomposed" and tariff_ref is not None:
        missing.append("complete_tariff_schedule")

    co2_delta_kg = (
        round(curr_co2_kg - prev_co2_kg, 8)
        if prev_co2_kg is not None and curr_co2_kg is not None
        else None
    )
    daily_co2_delta_kg = (
        round(base["daily_delta_kwh"] * factor_receipt["factor_value"], 8)
        if base["daily_delta_kwh"] is not None and factor_receipt["factor_value"] is not None
        else None
    )

    return {
        **base,
        "daily_avg_kwh": [daily_prev, daily_curr],
        "daily_pct_change": daily_pct_change,
        "daily_change_rate": daily_pct_change,
        "volume_effect_cny": decomposition["volume_effect_cny"],
        "price_effect_cny": decomposition["price_effect_cny"],
        "unexplained_amount_cny": decomposition["unexplained_amount_cny"],
        "cost_decomposition": decomposition,
        "abnormal_load_fluctuation": abnormal_load,
        "abnormal_fluctuation_alerts": 1 if abnormal_load else 0,
        "confidence_threshold": confidence_threshold,
        "tou_accounting_available": tou_accounting_available,
        "previous_accounting": prev_accounting,
        "current_accounting": curr_accounting,
        "factor_receipt": factor_receipt,
        "previous_co2_kg": prev_co2_kg,
        "current_co2_kg": curr_co2_kg,
        "co2_delta_kg": co2_delta_kg,
        "daily_co2_delta_kg": daily_co2_delta_kg,
        "missing": list(dict.fromkeys(missing)),
        "reasons": list(dict.fromkeys(reasons)),
        "summary": _build_summary_text(
            status=base["comparison_status"],
            days=base["days"],
            total_delta_kwh=base["total_delta_kwh"],
            daily_delta_kwh=base["daily_delta_kwh"],
            daily_prev=daily_prev,
            daily_curr=daily_curr,
            abnormal_load=abnormal_load,
        ),
    }


class EnergyBillCompareTool(BaseTool):
    """Compare two electricity bill periods without fabricating savings."""

    name = "energy_bill_compare"
    description = (
        "对同一表计与口径的两期电费账单进行日均归一化对比、电价/电量分解、"
        "异常负荷波动诊断与版本锁定碳排核算。不满足基线条件时不生成确定节能结论。"
    )
    parameters = [
        {
            "name": "previous",
            "type": "object",
            "required": True,
            "description": "上期账单对象（含 meter_alias, start, end, energy_kwh 等字段）。",
        },
        {
            "name": "current",
            "type": "object",
            "required": True,
            "description": "本期账单对象（含 meter_alias, start, end, energy_kwh 等字段）。",
        },
        {
            "name": "tariff_ref",
            "type": "object",
            "required": False,
            "description": "可选费率方案（平段、峰谷或阶梯费率字典，或费率名称字符串）。",
        },
        {
            "name": "region",
            "type": "string",
            "required": False,
            "default": "national",
            "description": "核算地区（默认 national / 全国）。",
        },
        {
            "name": "reference_year",
            "type": "number",
            "required": False,
            "default": 2024,
            "description": "电力排放因子统计年份（默认 2024）。",
        },
        {
            "name": "pinned_factor_version",
            "type": "string",
            "required": False,
            "description": "可选锁定因子版本（如 2023_v1_orig、2023_v2_revised、2024_v1）。",
        },
        {
            "name": "confidence_threshold",
            "type": "number",
            "required": False,
            "default": DEFAULT_CONFIDENCE_THRESHOLD,
            "description": "OCR 字段可信度阈值（默认 0.90），低于该阈值的分时或读数字段置空。",
        },
    ]

    def execute(self, **kwargs) -> ToolResult:
        previous = kwargs.get("previous")
        current = kwargs.get("current")
        if previous is None or current is None:
            return ToolResult(
                False,
                error="previous 和 current 两期账单参数均为必填。",
                metadata={"code": "VALIDATION"},
            )
        tariff_ref = kwargs.get("tariff_ref")
        region = kwargs.get("region", "national")
        reference_year = kwargs.get("reference_year", 2024)
        pinned_factor_version = kwargs.get("pinned_factor_version")
        confidence_threshold = kwargs.get("confidence_threshold", DEFAULT_CONFIDENCE_THRESHOLD)

        if isinstance(reference_year, bool) or not isinstance(reference_year, int):
            return ToolResult(
                False,
                error="reference_year 必须为整数年份。",
                metadata={"code": "VALIDATION"},
            )
        if pinned_factor_version is not None and not isinstance(pinned_factor_version, str):
            return ToolResult(
                False,
                error="pinned_factor_version 必须为字符串。",
                metadata={"code": "VALIDATION"},
            )
        if not _is_finite_number(confidence_threshold) or not (0.0 <= float(confidence_threshold) <= 1.0):
            return ToolResult(
                False,
                error="confidence_threshold 必须为 0 到 1 之间的有限数。",
                metadata={"code": "VALIDATION"},
            )

        try:
            data = compare_energy_bills(
                previous,
                current,
                tariff_ref=tariff_ref,
                region=region,
                reference_year=reference_year,
                pinned_factor_version=pinned_factor_version,
                confidence_threshold=float(confidence_threshold),
            )
        except (TypeError, ValueError) as exc:
            return ToolResult(False, error=str(exc), metadata={"code": "VALIDATION"})
        return ToolResult(True, data=data)
