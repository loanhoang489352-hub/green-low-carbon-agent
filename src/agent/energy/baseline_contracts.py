"""M1/M2 baseline, behavior 3-state adherence, evidence & claim schemas.

Strictly implements section 3 of docs/design/green-agent-delivery-20270102.md:
- BillPeriod & compare_bill_periods
- PlannedOpportunity & compute_adherence_metrics (3-state display + formula note)
- ActivityEvidence
- Claim
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
import math
from numbers import Real
from typing import Any, Dict, List, Optional, Sequence


VALID_MEASUREMENT_SCOPES = frozenset({
    "grid_import",
    "net_meter",
    "submeter",
    "pv_generation",
    "ev_charging",
})

VALID_READ_TYPES = frozenset({
    "actual",
    "estimated",
    "meter_replaced",
})

VALID_OUTCOMES = frozenset({
    "full_execution",
    "partial_execution",
    "explicit_not_done",
    "no_opportunity",
    "no_reply",
    "technical_missing",
})

ADHERENCE_THREE_STATE_LABELS: Dict[str, str] = {
    "full_execution": "完整执行 ✓",
    "partial_execution": "部分执行 ◐",
    "no_reply": "未回复 ○",
}

ADHERENCE_FORMULA_NOTE = "坚持率 = 完整执行 / 应执行项；未回复单列，不计入成功或失败"

VALID_CLAIM_RECORD_KINDS = frozenset({
    "actual_emission",
    "avoided_emission",
    "activity_only",
    "saving_estimate",
})

VALID_EVIDENCE_TYPES = frozenset({
    "planned",
    "self_reported",
    "metered",
    "model_estimated",
    "external_certificate",
})

VALID_GASES = frozenset({"CO2", "CO2e"})


def _require_nonempty_str(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a nonempty string")
    return value.strip()


def _require_positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field_name} must be a positive integer >= 1")
    return value


def _require_finite_number(value: Any, field_name: str, allow_negative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError(f"{field_name} must be a finite number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{field_name} must be a finite number")
    if not allow_negative and num < 0:
        raise ValueError(f"{field_name} must be nonnegative")
    return num


def _parse_iso_date_or_datetime(value: str, field_name: str) -> datetime:
    text = _require_nonempty_str(value, field_name)
    norm = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        if "T" in norm or " " in norm:
            return datetime.fromisoformat(norm)
        d = date.fromisoformat(norm)
        return datetime(d.year, d.month, d.day)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid ISO date or datetime: {value!r}") from exc


# ========== BillPeriod & Two-Period Comparison ==========

@dataclass(frozen=True)
class BillPeriod:
    """Validated utility bill period (left-closed [start, end) right-open)."""
    meter_alias: str
    start: str
    end: str
    timezone: str
    measurement_scope: str
    read_type: str
    energy_kwh: float
    source: str
    revision: int = 1
    billed_amount_cny: Optional[float] = None
    peak_kwh: Optional[float] = None
    valley_kwh: Optional[float] = None

    def __post_init__(self) -> None:
        _require_nonempty_str(self.meter_alias, "meter_alias")
        _require_nonempty_str(self.timezone, "timezone")
        _require_nonempty_str(self.source, "source")
        _require_positive_int(self.revision, "revision")

        if self.measurement_scope not in VALID_MEASUREMENT_SCOPES:
            raise ValueError(f"Unsupported measurement_scope: {self.measurement_scope!r}")
        if self.read_type not in VALID_READ_TYPES:
            raise ValueError(f"Unsupported read_type: {self.read_type!r}")

        start_dt = _parse_iso_date_or_datetime(self.start, "start")
        end_dt = _parse_iso_date_or_datetime(self.end, "end")
        if end_dt <= start_dt:
            raise ValueError("end must be strictly after start")

        allow_neg = self.measurement_scope == "net_meter"
        energy = _require_finite_number(self.energy_kwh, "energy_kwh", allow_negative=allow_neg)

        if self.billed_amount_cny is not None:
            _require_finite_number(self.billed_amount_cny, "billed_amount_cny", allow_negative=allow_neg)

        peak = None
        if self.peak_kwh is not None:
            peak = _require_finite_number(self.peak_kwh, "peak_kwh", allow_negative=False)
        valley = None
        if self.valley_kwh is not None:
            valley = _require_finite_number(self.valley_kwh, "valley_kwh", allow_negative=False)
        if peak is not None and valley is not None and not allow_neg:
            if peak + valley > energy + 1e-6:
                raise ValueError("peak_kwh + valley_kwh cannot exceed energy_kwh")

    @property
    def days(self) -> int:
        start_dt = _parse_iso_date_or_datetime(self.start, "start")
        end_dt = _parse_iso_date_or_datetime(self.end, "end")
        delta = end_dt - start_dt
        return int(delta.total_seconds() // 86400)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compare_bill_periods(
    previous: BillPeriod,
    current: BillPeriod,
    tariff_ref: Optional[str] = None,
) -> Dict[str, Any]:
    """Compare two bill periods on the same meter and scope without fabricating savings."""
    if not isinstance(previous, BillPeriod) or not isinstance(current, BillPeriod):
        raise TypeError("previous and current must be BillPeriod instances")

    prev_days = previous.days
    curr_days = current.days
    missing: List[str] = []
    reasons: List[str] = []

    if previous.billed_amount_cny is None or current.billed_amount_cny is None:
        missing.append("billed_amount")
    missing.append("baseline_history")

    if previous.meter_alias != current.meter_alias:
        reasons.append("different_meter_alias")
    if previous.measurement_scope != current.measurement_scope:
        reasons.append("different_measurement_scope")

    prev_start = _parse_iso_date_or_datetime(previous.start, "previous.start")
    prev_end = _parse_iso_date_or_datetime(previous.end, "previous.end")
    curr_start = _parse_iso_date_or_datetime(current.start, "current.start")
    curr_end = _parse_iso_date_or_datetime(current.end, "current.end")
    if curr_start < prev_end and prev_start < curr_end:
        reasons.append("overlapping_periods")

    if previous.read_type == "estimated" or current.read_type == "estimated":
        reasons.append("estimated_read_included")
    if previous.read_type == "meter_replaced" or current.read_type == "meter_replaced":
        reasons.append("meter_replaced")

    hard_blockers = {"different_meter_alias", "different_measurement_scope", "overlapping_periods", "meter_replaced"}
    if any(r in hard_blockers for r in reasons):
        return {
            "comparison_status": "not_comparable",
            "days": [prev_days, curr_days],
            "total_delta_kwh": None,
            "daily_delta_kwh": None,
            "pct_change": None,
            "cost_delta_cny": None,
            "saving_estimate": None,
            "tariff_ref": tariff_ref,
            "missing": missing,
            "reasons": reasons,
        }

    if prev_days != curr_days:
        reasons.append("different_period_lengths")
    reasons.append("insufficient_history_for_attribution")

    total_delta_kwh = round(current.energy_kwh - previous.energy_kwh, 6)
    if prev_days > 0 and curr_days > 0:
        daily_prev = previous.energy_kwh / prev_days
        daily_curr = current.energy_kwh / curr_days
        daily_delta_kwh: Optional[float] = round(daily_curr - daily_prev, 6)
    else:
        daily_delta_kwh = None
        reasons.append("invalid_period_days")

    pct_change: Optional[float] = (
        None
        if previous.energy_kwh == 0
        else round((current.energy_kwh - previous.energy_kwh) / previous.energy_kwh, 6)
    )
    cost_delta_cny: Optional[float] = (
        None
        if previous.billed_amount_cny is None or current.billed_amount_cny is None
        else round(current.billed_amount_cny - previous.billed_amount_cny, 2)
    )

    return {
        "comparison_status": "descriptive_only",
        "days": [prev_days, curr_days],
        "total_delta_kwh": total_delta_kwh,
        "daily_delta_kwh": daily_delta_kwh,
        "pct_change": pct_change,
        "cost_delta_cny": cost_delta_cny,
        "saving_estimate": None,
        "tariff_ref": tariff_ref,
        "missing": missing,
        "reasons": reasons,
    }


# ========== PlannedOpportunity & Behavior Adherence 3-State Summary ==========

@dataclass(frozen=True)
class PlannedOpportunity:
    """Scheduled behavioral opportunity with mutually-exclusive outcome state."""
    household_alias: str
    action_id: str
    plan_version: str
    scheduled_at: str
    opportunity_id: str
    decision_id: str
    outcome: str
    event_time: Optional[str] = None
    revision: int = 1

    def __post_init__(self) -> None:
        _require_nonempty_str(self.household_alias, "household_alias")
        _require_nonempty_str(self.action_id, "action_id")
        _require_nonempty_str(self.plan_version, "plan_version")
        _parse_iso_date_or_datetime(self.scheduled_at, "scheduled_at")
        _require_nonempty_str(self.opportunity_id, "opportunity_id")
        _require_nonempty_str(self.decision_id, "decision_id")
        _require_positive_int(self.revision, "revision")
        if self.outcome not in VALID_OUTCOMES:
            raise ValueError(f"Invalid outcome {self.outcome!r}; must be one of {sorted(VALID_OUTCOMES)}")
        if self.event_time is not None:
            _parse_iso_date_or_datetime(self.event_time, "event_time")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _compute_single_action_adherence(items: Sequence[PlannedOpportunity]) -> Dict[str, Any]:
    # Deduplicate by opportunity_id keeping highest revision; reject conflicting same-revision duplicates.
    latest_by_opp: Dict[str, PlannedOpportunity] = {}
    for item in items:
        existing = latest_by_opp.get(item.opportunity_id)
        if existing is None or item.revision > existing.revision:
            latest_by_opp[item.opportunity_id] = item
        elif item.revision == existing.revision and item.outcome != existing.outcome:
            raise ValueError(
                f"Conflicting outcomes for opportunity_id={item.opportunity_id!r} at revision={item.revision}"
            )

    deduped = list(latest_by_opp.values())
    counts: Dict[str, int] = {k: 0 for k in sorted(VALID_OUTCOMES)}
    for opp in deduped:
        counts[opp.outcome] += 1

    total_planned = len(deduped)
    full_count = counts["full_execution"]
    partial_count = counts["partial_execution"]
    not_done_count = counts["explicit_not_done"]
    no_opp_count = counts["no_opportunity"]
    no_reply_count = counts["no_reply"]
    tech_missing_count = counts["technical_missing"]

    full_adherence_rate: Optional[float] = (
        None if total_planned == 0 else full_count / total_planned
    )
    responded_valid = full_count + partial_count + not_done_count
    legacy_encouragement_rate: Optional[float] = (
        None if responded_valid == 0 else (full_count + partial_count) / responded_valid
    )
    no_reply_rate: Optional[float] = (
        None if total_planned == 0 else no_reply_count / total_planned
    )
    lower_bound_rate: Optional[float] = full_adherence_rate
    upper_bound_rate: Optional[float] = (
        None if total_planned == 0 else (full_count + no_reply_count + tech_missing_count) / total_planned
    )

    return {
        "total_planned": total_planned,
        "counts": counts,
        "full_adherence_rate": full_adherence_rate,
        "legacy_encouragement_rate": legacy_encouragement_rate,
        "responded_valid_count": responded_valid,
        "no_reply_count": no_reply_count,
        "no_reply_rate": no_reply_rate,
        "no_opportunity_count": no_opp_count,
        "technical_missing_count": tech_missing_count,
        "sensitivity_bounds": {
            "lower_bound_rate": lower_bound_rate,
            "upper_bound_rate": upper_bound_rate,
        },
        "display_labels": dict(ADHERENCE_THREE_STATE_LABELS),
        "three_state_summary": {
            ADHERENCE_THREE_STATE_LABELS["full_execution"]: full_count,
            ADHERENCE_THREE_STATE_LABELS["partial_execution"]: partial_count,
            ADHERENCE_THREE_STATE_LABELS["no_reply"]: no_reply_count,
        },
        "formula_note": ADHERENCE_FORMULA_NOTE,
    }


def compute_adherence_metrics(
    opportunities: Sequence[PlannedOpportunity],
    action_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute adherence metrics strictly per action_id without cross-action backfill."""
    for opp in opportunities:
        if not isinstance(opp, PlannedOpportunity):
            raise TypeError("All entries must be PlannedOpportunity instances")

    if action_id is not None:
        target_action = _require_nonempty_str(action_id, "action_id")
        filtered = [o for o in opportunities if o.action_id == target_action]
        result = _compute_single_action_adherence(filtered)
        result["action_id"] = target_action
        result["cross_action_backfill"] = False
        return result

    grouped: Dict[str, List[PlannedOpportunity]] = {}
    for opp in opportunities:
        grouped.setdefault(opp.action_id, []).append(opp)

    if len(grouped) == 1:
        only_action, items = next(iter(grouped.items()))
        result = _compute_single_action_adherence(items)
        result["action_id"] = only_action
        result["cross_action_backfill"] = False
        result["by_action"] = {only_action: dict(result)}
        return result

    by_action = {
        act: _compute_single_action_adherence(items)
        for act, items in sorted(grouped.items())
    }
    return {
        "action_id": None,
        "cross_action_backfill": False,
        "by_action": by_action,
        "display_labels": dict(ADHERENCE_THREE_STATE_LABELS),
        "formula_note": ADHERENCE_FORMULA_NOTE,
    }


# ========== ActivityEvidence & Claim Schemas ==========

@dataclass(frozen=True)
class ActivityEvidence:
    """Server-scoped activity evidence with immutable revision/supersedes/withdrawal metadata."""
    event_id: str
    occurred_from: str
    occurred_until: str
    recorded_at: str
    scope: str
    channel: str
    source_ref: str
    revision: int = 1
    supersedes: Optional[str] = None
    withdrawn_at: Optional[str] = None

    def __post_init__(self) -> None:
        _require_nonempty_str(self.event_id, "event_id")
        start_dt = _parse_iso_date_or_datetime(self.occurred_from, "occurred_from")
        end_dt = _parse_iso_date_or_datetime(self.occurred_until, "occurred_until")
        if end_dt < start_dt:
            raise ValueError("occurred_until cannot be earlier than occurred_from")
        _parse_iso_date_or_datetime(self.recorded_at, "recorded_at")
        _require_nonempty_str(self.scope, "scope")
        _require_nonempty_str(self.channel, "channel")
        _require_nonempty_str(self.source_ref, "source_ref")
        _require_positive_int(self.revision, "revision")
        if self.supersedes is not None:
            _require_nonempty_str(self.supersedes, "supersedes")
        if self.withdrawn_at is not None:
            _parse_iso_date_or_datetime(self.withdrawn_at, "withdrawn_at")

    @property
    def is_withdrawn(self) -> bool:
        return self.withdrawn_at is not None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Claim:
    """Carbon or energy claim separating evidence type, gas boundary, and factor version."""
    event_id: str
    record_kind: str
    evidence_type: str
    boundary: str
    gas: str
    factor_version: Optional[str]
    amount: Optional[float]
    uncertainty: Optional[Dict[str, Any]] = None
    calculation_version: str = "v1"

    def __post_init__(self) -> None:
        _require_nonempty_str(self.event_id, "event_id")
        if self.record_kind not in VALID_CLAIM_RECORD_KINDS:
            raise ValueError(f"Unsupported record_kind: {self.record_kind!r}")
        if self.evidence_type not in VALID_EVIDENCE_TYPES:
            raise ValueError(f"Unsupported evidence_type: {self.evidence_type!r}")
        _require_nonempty_str(self.boundary, "boundary")
        if self.gas not in VALID_GASES:
            raise ValueError(f"Unsupported gas: {self.gas!r}; must be CO2 or CO2e")
        if self.factor_version is not None:
            _require_nonempty_str(self.factor_version, "factor_version")
        if self.amount is not None:
            _require_finite_number(self.amount, "amount", allow_negative=True)
        if self.uncertainty is not None and not isinstance(self.uncertainty, dict):
            raise ValueError("uncertainty must be a dict or None")
        _require_nonempty_str(self.calculation_version, "calculation_version")

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
