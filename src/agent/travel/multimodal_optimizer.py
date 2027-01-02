"""M3 (D01 + D02): Multimodal transfer solver and door-to-door travel presentation.

Implements bounded, evidence-preserving intercity multimodal trip optimization:
- Never fabricates train numbers or check-in cutoffs when live schedule or cutoff
  evidence is missing.
- Caps direct trunk enumeration (default 8) with an explicit sample scope note.
- Enforces station continuity, transfer-forbidden rules, and absolute-time
  chronology (including cross-midnight and cross-timezone timestamps while
  preserving original service_date).
- Evaluates exact check-in margin:
    first_mile_margin_min = (checkin_cutoff - first_mile.arrive_time) - security_walk_min
  and classifies plans into three states: reachable, unreachable, needs_check.
- Strictly separates ticket/seat availability (available | sold_out | unknown)
  from time reachability.
- Preserves partial subtotals and carbon coverage scope when last-mile (or
  first-mile) segments are missing.
- Computes multi-objective Pareto frontier over
  (co2_kg, total_duration_min, total_fare_cny, transfer_comfort_score).
- Solves return trips independently without copying outbound segments or margins.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone as dt_timezone
import math
from typing import Any, Iterable, Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Asia/Shanghai"
DEFAULT_MAX_TRUNK_SAMPLES = 8
DEFAULT_MIN_TRANSFER_MIN = 15.0

VALID_ROLES = frozenset({"first_mile", "trunk", "last_mile"})
VALID_AVAILABILITY = frozenset({"available", "sold_out", "unknown"})
VALID_FEASIBILITY = frozenset({"reachable", "unreachable", "needs_check"})

_BEIJING_FALLBACK = dt_timezone(timedelta(hours=8))


def _resolve_tz(tz_name: str):
    name = str(tz_name or DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name in {"Asia/Shanghai", "Asia/Chongqing", "Asia/Beijing", "PRC", "CST"}:
            return _BEIJING_FALLBACK
        raise ValueError(f"Unsupported timezone: {name}")


def _parse_iso_dt(value: str, tz_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Timestamp must be a non-empty ISO8601 string")
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None or dt.utcoffset() is None:
        dt = dt.replace(tzinfo=_resolve_tz(tz_name))
    return dt


def _diff_minutes(later: datetime, earlier: datetime) -> float:
    delta_sec = (later.astimezone(dt_timezone.utc) - earlier.astimezone(dt_timezone.utc)).total_seconds()
    return round(delta_sec / 60.0, 4)


def _is_finite_non_negative(value: Optional[float]) -> bool:
    return value is None or (isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0.0)


@dataclass(frozen=True)
class TripSegment:
    """Single leg of a multimodal intercity journey."""

    segment_id: str
    role: str  # "first_mile" | "trunk" | "last_mile"
    mode: str
    service_date: str
    origin_station: str
    dest_station: str
    depart_time: str
    arrive_time: str
    timezone: str = DEFAULT_TIMEZONE
    checkin_cutoff: Optional[str] = None
    security_walk_min: float = 0.0
    fare_cny: Optional[float] = None
    availability: str = "unknown"  # "available" | "sold_out" | "unknown"
    distance_km: Optional[float] = None
    co2_kg: Optional[float] = None
    source_time: Optional[str] = None
    transfer_forbidden: bool = False
    # Optional interval / transfer-detail fields for conservative bounds
    earliest_arrive_time: Optional[str] = None
    latest_arrive_time: Optional[str] = None
    min_transfer_min: Optional[float] = None
    transfer_walk_included: bool = False
    station_exit_walk_min: float = 0.0
    co2_boundary: Optional[str] = None
    last_service_risk: Optional[str] = None
    delay_minutes: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.segment_id, str) or not self.segment_id.strip():
            raise ValueError("segment_id must be a non-empty string")
        if self.role not in VALID_ROLES:
            raise ValueError(f"role must be one of {sorted(VALID_ROLES)}, got {self.role!r}")
        if not isinstance(self.mode, str) or not self.mode.strip():
            raise ValueError("mode must be a non-empty string")
        if not isinstance(self.service_date, str) or not self.service_date.strip():
            raise ValueError("service_date must be a non-empty YYYY-MM-DD string")
        if self.availability not in VALID_AVAILABILITY:
            raise ValueError(
                f"availability must be one of {sorted(VALID_AVAILABILITY)}, got {self.availability!r}"
            )
        for field_name, val in (
            ("security_walk_min", self.security_walk_min),
            ("station_exit_walk_min", self.station_exit_walk_min),
            ("fare_cny", self.fare_cny),
            ("distance_km", self.distance_km),
            ("co2_kg", self.co2_kg),
            ("min_transfer_min", self.min_transfer_min),
            ("delay_minutes", self.delay_minutes),
        ):
            if not _is_finite_non_negative(val):
                raise ValueError(f"{field_name} must be a finite non-negative number, got {val!r}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class MultimodalPlan:
    """Evaluated candidate combining first-mile, trunk, and optional last-mile segments."""

    plan_id: str
    direction: str
    first_mile: Optional[TripSegment]
    trunk: TripSegment
    last_mile: Optional[TripSegment]
    feasibility: str  # "reachable" | "unreachable" | "needs_check"
    availability: str  # "available" | "sold_out" | "unknown"
    bookable: bool
    first_mile_margin_min: Optional[float]
    first_mile_margin_range_min: Optional[tuple[float, float]]
    last_mile_margin_min: Optional[float]
    total_duration_min: Optional[float]
    total_fare_cny: Optional[float]
    fare_complete: bool
    co2_kg: Optional[float]
    carbon_complete: bool
    carbon_coverage_scope: str
    transfer_comfort_score: float
    partial_subtotal: bool
    missing_segments: tuple[str, ...] = field(default_factory=tuple)
    missing_evidence: tuple[str, ...] = field(default_factory=tuple)
    rejection_reasons: tuple[str, ...] = field(default_factory=tuple)
    cross_midnight: bool = False
    service_dates: tuple[str, ...] = field(default_factory=tuple)
    last_service_risks: tuple[str, ...] = field(default_factory=tuple)
    connection_infeasible: bool = False
    delay_propagated_min: float = 0.0
    fallback_options: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    pareto_optimal: bool = False
    rank: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["missing_segments"] = list(self.missing_segments)
        data["missing_evidence"] = list(self.missing_evidence)
        data["rejection_reasons"] = list(self.rejection_reasons)
        data["service_dates"] = list(self.service_dates)
        data["last_service_risks"] = list(self.last_service_risks)
        data["fallback_options"] = [dict(opt) for opt in self.fallback_options]
        if self.first_mile_margin_range_min is not None:
            data["first_mile_margin_range_min"] = list(self.first_mile_margin_range_min)
        return data


@dataclass(frozen=True)
class OptimizationResult:
    """Structured output of multimodal_trip_optimizer / plan_return_trip."""

    status: str  # "OK" | "PARTIAL" | "NEEDS_CHECK" | "NO_FEASIBLE_PLAN" | "UNVERIFIED" | "DEGRADED"
    direction: str
    live_schedule_available: bool
    fabricated_trains: int
    max_trunk_samples: int
    trunk_total_count: int
    trunk_sampled_count: int
    truncated: bool
    sample_scope_note: str
    feasible_plans: tuple[MultimodalPlan, ...]
    needs_check_plans: tuple[MultimodalPlan, ...]
    unreachable_plans: tuple[MultimodalPlan, ...]
    status_zh: str = "待核验"
    confirmable_count: int = 0
    train_numbers: frozenset[str] = field(default_factory=frozenset)
    degraded_reason: Optional[str] = None
    independent_solve: bool = True
    copied_from_outbound: bool = False
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "status_zh": self.status_zh,
            "direction": self.direction,
            "live_schedule_available": self.live_schedule_available,
            "fabricated_trains": self.fabricated_trains,
            "confirmable_count": self.confirmable_count,
            "train_numbers": sorted(self.train_numbers),
            "max_trunk_samples": self.max_trunk_samples,
            "trunk_total_count": self.trunk_total_count,
            "trunk_sampled_count": self.trunk_sampled_count,
            "truncated": self.truncated,
            "sample_scope_note": self.sample_scope_note,
            "feasible_plans": [p.to_dict() for p in self.feasible_plans],
            "needs_check_plans": [p.to_dict() for p in self.needs_check_plans],
            "unreachable_plans": [p.to_dict() for p in self.unreachable_plans],
            "degraded_reason": self.degraded_reason,
            "independent_solve": self.independent_solve,
            "copied_from_outbound": self.copied_from_outbound,
            "warnings": list(self.warnings),
        }


def _aggregate_availability(segments: Sequence[TripSegment]) -> str:
    statuses = {seg.availability for seg in segments}
    if "sold_out" in statuses:
        return "sold_out"
    if "unknown" in statuses:
        return "unknown"
    return "available"


def _compute_transfer_comfort(
    first_margin: Optional[float],
    last_margin: Optional[float],
    walk_min: float,
    num_transfers: int,
) -> float:
    """Deterministic comfort score in [0.0, 1.0]; higher is more comfortable."""
    score = 1.0
    # Transfer count penalty
    score -= 0.08 * max(0, num_transfers)
    # Walking penalty (up to 0.25 at 25+ min walk)
    score -= min(0.25, max(0.0, walk_min) * 0.01)

    for margin in (first_margin, last_margin):
        if margin is None:
            score -= 0.10
        elif margin < 0:
            score -= 0.50
        elif margin < 10.0:
            # Tight transfer penalty
            score -= (10.0 - margin) * 0.025
        elif margin > 90.0:
            # Excessively long wait penalty
            score -= min(0.20, (margin - 90.0) * 0.002)

    return round(max(0.0, min(1.0, score)), 4)


def _dominates(a: MultimodalPlan, b: MultimodalPlan) -> bool:
    """Return True iff plan A Pareto-dominates plan B on (co2, duration, fare, -comfort)."""
    if a.plan_id == b.plan_id:
        return False

    # Build (minimize) pairs; None cannot beat a known finite value.
    pairs: list[tuple[Optional[float], Optional[float]]] = [
        (a.co2_kg, b.co2_kg),
        (a.total_duration_min, b.total_duration_min),
        (a.total_fare_cny, b.total_fare_cny),
        (-a.transfer_comfort_score, -b.transfer_comfort_score),
    ]

    strictly_better = False
    for va, vb in pairs:
        if va is None and vb is None:
            continue
        if va is None and vb is not None:
            return False
        if va is not None and vb is None:
            # Known finite value is not worse than unknown, but we don't claim strict dominance
            # solely from missing data on the opponent.
            continue
        assert va is not None and vb is not None
        if va > vb + 1e-9:
            return False
        if va < vb - 1e-9:
            strictly_better = True

    return strictly_better


def _mark_pareto_and_rank(plans: list[MultimodalPlan]) -> tuple[MultimodalPlan, ...]:
    if not plans:
        return ()
    pareto_flags: list[bool] = []
    for i, cand in enumerate(plans):
        dominated = any(_dominates(other, cand) for j, other in enumerate(plans) if i != j)
        pareto_flags.append(not dominated)

    tagged = [
        replace(p, pareto_optimal=flag)
        for p, flag in zip(plans, pareto_flags)
    ]

    def _sort_key(p: MultimodalPlan):
        co2_key = (0, p.co2_kg) if p.co2_kg is not None else (1, float("inf"))
        dur_key = (0, p.total_duration_min) if p.total_duration_min is not None else (1, float("inf"))
        fare_key = (0, p.total_fare_cny) if p.total_fare_cny is not None else (1, float("inf"))
        return (
            0 if p.bookable else 1,
            0 if p.pareto_optimal else 1,
            co2_key,
            dur_key,
            fare_key,
            -p.transfer_comfort_score,
            p.plan_id,
        )

    tagged.sort(key=_sort_key)
    ranked = [
        replace(p, rank=idx)
        for idx, p in enumerate(tagged, start=1)
    ]
    return tuple(ranked)


def _evaluate_combination(
    first_mile: Optional[TripSegment],
    trunk: TripSegment,
    last_mile: Optional[TripSegment],
    *,
    direction: str,
    default_min_transfer_min: float,
    allow_transfer_buffer_fallback: bool = False,
) -> MultimodalPlan:
    segments = [s for s in (first_mile, trunk, last_mile) if s is not None]
    plan_id = "__".join(
        [
            direction,
            first_mile.segment_id if first_mile else "no_first",
            trunk.segment_id,
            last_mile.segment_id if last_mile else "no_last",
        ]
    )

    availability = _aggregate_availability(segments)
    missing_segments: list[str] = []
    if first_mile is None:
        missing_segments.append("first_mile")
    if last_mile is None:
        missing_segments.append("last_mile")
    partial_subtotal = bool(missing_segments)

    missing_evidence: list[str] = []
    rejection_reasons: list[str] = []
    last_service_risks: list[str] = []
    for seg in segments:
        if seg.last_service_risk:
            last_service_risks.append(f"{seg.role}:{seg.last_service_risk}")

    service_dates = tuple(dict.fromkeys(seg.service_date for seg in segments))

    # Parse timestamps
    parsed: dict[str, tuple[datetime, datetime]] = {}
    parse_error = False
    for seg in segments:
        try:
            dep = _parse_iso_dt(seg.depart_time, seg.timezone)
            arr = _parse_iso_dt(seg.arrive_time, seg.timezone)
            parsed[seg.role] = (dep, arr)
            if dep > arr:
                rejection_reasons.append(f"time_inversion:{seg.role}")
        except ValueError:
            parse_error = True
            rejection_reasons.append(f"invalid_timestamp:{seg.role}")

    # Cross-midnight detection (comparing calendar dates in each segment's local timezone)
    cross_midnight = False
    if not parse_error and parsed:
        all_dates = set()
        for seg in segments:
            dep, arr = parsed[seg.role]
            seg_tz = _resolve_tz(seg.timezone)
            dep_local = dep.astimezone(seg_tz)
            arr_local = arr.astimezone(seg_tz)
            if dep_local.date() != arr_local.date():
                cross_midnight = True
            all_dates.add(dep_local.date().isoformat())
            all_dates.add(arr_local.date().isoformat())
        if len(all_dates) > 1:
            cross_midnight = True

    # Role checks
    if first_mile is not None and first_mile.role != "first_mile":
        rejection_reasons.append("invalid_role:first_mile")
    if trunk.role != "trunk":
        rejection_reasons.append("invalid_role:trunk")
    if last_mile is not None and last_mile.role != "last_mile":
        rejection_reasons.append("invalid_role:last_mile")

    # Transfer forbidden check
    for seg in segments:
        if seg.transfer_forbidden:
            rejection_reasons.append(f"transfer_forbidden:{seg.role}")

    # Station continuity check
    if first_mile is not None:
        if first_mile.dest_station.strip() != trunk.origin_station.strip():
            rejection_reasons.append("station_discontinuity:first_mile_to_trunk")
    if last_mile is not None:
        if trunk.dest_station.strip() != last_mile.origin_station.strip():
            rejection_reasons.append("station_discontinuity:trunk_to_last_mile")

    first_mile_margin: Optional[float] = None
    first_mile_margin_range: Optional[tuple[float, float]] = None
    last_mile_margin: Optional[float] = None
    first_state = "reachable"
    last_state = "reachable"
    effective_security_walk = 0.0

    delay_propagated_min = round(sum(float(seg.delay_minutes or 0.0) for seg in segments), 4)
    if not parse_error and "trunk" in parsed:
        trunk_dep, trunk_arr = parsed["trunk"]
        if trunk.delay_minutes > 0:
            trunk_arr = trunk_arr + timedelta(minutes=float(trunk.delay_minutes))

        # Check-in cutoff validation
        cutoff_dt: Optional[datetime] = None
        if trunk.checkin_cutoff is not None:
            try:
                cutoff_dt = _parse_iso_dt(trunk.checkin_cutoff, trunk.timezone)
                if cutoff_dt > trunk_dep:
                    rejection_reasons.append("time_inversion:checkin_cutoff_after_depart")
            except ValueError:
                rejection_reasons.append("invalid_timestamp:checkin_cutoff")

        # Evaluate first-mile -> trunk transfer
        if first_mile is not None and "first_mile" in parsed:
            fm_dep, fm_arr = parsed["first_mile"]
            fm_delay = timedelta(minutes=float(first_mile.delay_minutes or 0.0))
            fm_arr = fm_arr + fm_delay
            if fm_arr > trunk_dep:
                rejection_reasons.append("time_inversion:first_mile_arrives_after_trunk_depart")
                if first_mile.delay_minutes > 0:
                    rejection_reasons.append("delay_consumed_transfer_buffer:first_mile")
                first_state = "unreachable"

            if first_mile.transfer_walk_included or trunk.transfer_walk_included:
                effective_security_walk = 0.0
            else:
                effective_security_walk = float(first_mile.security_walk_min) + float(trunk.security_walk_min)

            # Interval arrival bounds if provided
            fm_early = fm_arr
            fm_late = fm_arr
            if first_mile.earliest_arrive_time is not None:
                try:
                    fm_early = _parse_iso_dt(first_mile.earliest_arrive_time, first_mile.timezone) + fm_delay
                except ValueError:
                    rejection_reasons.append("invalid_timestamp:first_mile_earliest_arrive")
            if first_mile.latest_arrive_time is not None:
                try:
                    fm_late = _parse_iso_dt(first_mile.latest_arrive_time, first_mile.timezone) + fm_delay
                except ValueError:
                    rejection_reasons.append("invalid_timestamp:first_mile_latest_arrive")
            if fm_early > fm_late:
                rejection_reasons.append("time_inversion:first_mile_arrival_interval")

            if cutoff_dt is None:
                # Use explicit same-station transfer buffer rule if declared on segment
                # or explicitly enabled by caller; otherwise NEVER fabricate checkin_cutoff.
                explicit_buffer: Optional[float] = None
                if trunk.min_transfer_min is not None:
                    explicit_buffer = float(trunk.min_transfer_min)
                elif first_mile.min_transfer_min is not None:
                    explicit_buffer = float(first_mile.min_transfer_min)
                elif allow_transfer_buffer_fallback:
                    explicit_buffer = float(default_min_transfer_min)

                if explicit_buffer is not None:
                    first_mile_margin = round(
                        _diff_minutes(trunk_dep, fm_arr) - explicit_buffer - effective_security_walk, 4
                    )
                    worst_margin = round(
                        _diff_minutes(trunk_dep, fm_late) - explicit_buffer - effective_security_walk, 4
                    )
                    best_margin = round(
                        _diff_minutes(trunk_dep, fm_early) - explicit_buffer - effective_security_walk, 4
                    )
                    first_mile_margin_range = (worst_margin, best_margin)
                    if best_margin < 0:
                        first_state = "unreachable"
                        rejection_reasons.append("first_mile_insufficient_transfer_buffer")
                        if first_mile.delay_minutes > 0:
                            rejection_reasons.append("delay_consumed_transfer_buffer:first_mile")
                    elif worst_margin < 0:
                        first_state = "needs_check"
                        missing_evidence.append("first_mile_arrival_certainty")
                    elif first_state != "unreachable":
                        first_state = "reachable"
                else:
                    missing_evidence.append("checkin_cutoff")
                    # Even against departure time, if best-case arrival + walk misses departure -> unreachable
                    best_dep_gap = _diff_minutes(trunk_dep, fm_early) - effective_security_walk
                    if best_dep_gap < 0:
                        first_state = "unreachable"
                        rejection_reasons.append("first_mile_misses_trunk_departure")
                    elif first_state != "unreachable":
                        first_state = "needs_check"
            else:
                first_mile_margin = round(_diff_minutes(cutoff_dt, fm_arr) - effective_security_walk, 4)
                worst_margin = round(_diff_minutes(cutoff_dt, fm_late) - effective_security_walk, 4)
                best_margin = round(_diff_minutes(cutoff_dt, fm_early) - effective_security_walk, 4)
                first_mile_margin_range = (worst_margin, best_margin)

                if best_margin < 0:
                    first_state = "unreachable"
                    rejection_reasons.append("first_mile_misses_checkin_cutoff")
                    if first_mile.delay_minutes > 0:
                        rejection_reasons.append("delay_consumed_transfer_buffer:first_mile")
                elif worst_margin < 0:
                    first_state = "needs_check"
                    missing_evidence.append("first_mile_arrival_certainty")
                else:
                    first_state = "reachable"
        elif first_mile is None:
            if trunk.checkin_cutoff is None:
                missing_evidence.append("checkin_cutoff")
            missing_evidence.append("first_mile")
            first_state = "needs_check"

        # Evaluate trunk -> last-mile transfer
        if last_mile is not None and "last_mile" in parsed:
            lm_dep, lm_arr = parsed["last_mile"]
            if lm_dep < trunk_arr:
                rejection_reasons.append("time_inversion:last_mile_departs_before_trunk_arrive")
                if trunk.delay_minutes > 0:
                    rejection_reasons.append("delay_missed_last_mile_connection")
                last_state = "unreachable"
            else:
                if last_mile.min_transfer_min is not None:
                    req_transfer = float(last_mile.min_transfer_min)
                elif trunk.transfer_walk_included or last_mile.transfer_walk_included:
                    req_transfer = 0.0
                elif (trunk.station_exit_walk_min + last_mile.security_walk_min) > 0:
                    req_transfer = float(trunk.station_exit_walk_min) + float(last_mile.security_walk_min)
                else:
                    req_transfer = float(default_min_transfer_min)

                last_mile_margin = round(_diff_minutes(lm_dep, trunk_arr) - req_transfer, 4)
                if last_mile_margin < 0:
                    last_state = "unreachable"
                    rejection_reasons.append("last_mile_insufficient_transfer_time")
                    if trunk.delay_minutes > 0:
                        rejection_reasons.append("delay_missed_last_mile_connection")
                else:
                    last_state = "reachable"

    # Determine overall feasibility
    if rejection_reasons or first_state == "unreachable" or last_state == "unreachable":
        feasibility = "unreachable"
    elif first_state == "needs_check" or last_state == "needs_check":
        feasibility = "needs_check"
    else:
        feasibility = "reachable"

    # Total duration across covered segments
    total_duration_min: Optional[float] = None
    if not parse_error and segments and all(seg.role in parsed for seg in segments):
        start_dt = parsed[segments[0].role][0]
        end_dt = parsed[segments[-1].role][1]
        dur = _diff_minutes(end_dt, start_dt)
        total_duration_min = dur if dur >= 0 else None

    # Fare aggregation
    fares = [seg.fare_cny for seg in segments if seg.fare_cny is not None]
    total_fare_cny = round(sum(fares), 2) if fares else None
    fare_complete = (not partial_subtotal) and (len(fares) == len(segments))

    # Carbon aggregation & coverage scope
    co2_values = [seg.co2_kg for seg in segments if seg.co2_kg is not None]
    co2_kg = round(sum(co2_values), 4) if co2_values else None
    carbon_complete = (not partial_subtotal) and (len(co2_values) == len(segments))
    if not co2_values:
        carbon_coverage_scope = "unverified"
    elif carbon_complete:
        carbon_coverage_scope = "door_to_door_complete"
    elif last_mile is None and first_mile is not None and len(co2_values) == len(segments):
        carbon_coverage_scope = "partial_first_mile_and_trunk_only"
    elif first_mile is None and last_mile is not None and len(co2_values) == len(segments):
        carbon_coverage_scope = "partial_trunk_and_last_mile_only"
    else:
        carbon_coverage_scope = "partial_subtotal"

    num_transfers = max(0, len(segments) - 1)
    comfort = _compute_transfer_comfort(
        first_mile_margin,
        last_mile_margin,
        effective_security_walk,
        num_transfers,
    )

    bookable = (feasibility == "reachable") and (availability == "available")
    connection_infeasible = feasibility == "unreachable"
    fallback_options: tuple[dict[str, Any], ...] = ()
    if connection_infeasible:
        fallback_options = (
            {
                "mode": "night_bus",
                "label": "夜班公交接驳",
                "note": "原接驳班次因延误或换乘余量不足不可达，建议核对当地夜班公交线路与实时时刻。",
                "verified": False,
            },
            {
                "mode": "ride_hailing",
                "label": "网约车/出租车接驳",
                "note": "原公共交通接驳不可达时的兜底方案，实时运力与费用以出行平台为准。",
                "verified": False,
            },
        )

    return MultimodalPlan(
        plan_id=plan_id,
        direction=direction,
        first_mile=first_mile,
        trunk=trunk,
        last_mile=last_mile,
        feasibility=feasibility,
        availability=availability,
        bookable=bookable,
        first_mile_margin_min=first_mile_margin,
        first_mile_margin_range_min=first_mile_margin_range,
        last_mile_margin_min=last_mile_margin,
        total_duration_min=total_duration_min,
        total_fare_cny=total_fare_cny,
        fare_complete=fare_complete,
        co2_kg=co2_kg,
        carbon_complete=carbon_complete,
        carbon_coverage_scope=carbon_coverage_scope,
        transfer_comfort_score=comfort,
        partial_subtotal=partial_subtotal,
        missing_segments=tuple(missing_segments),
        missing_evidence=tuple(dict.fromkeys(missing_evidence)),
        rejection_reasons=tuple(dict.fromkeys(rejection_reasons)),
        cross_midnight=cross_midnight,
        service_dates=service_dates,
        last_service_risks=tuple(last_service_risks),
        connection_infeasible=connection_infeasible,
        delay_propagated_min=delay_propagated_min,
        fallback_options=fallback_options,
    )


def multimodal_trip_optimizer(
    first_mile_options: Optional[Sequence[TripSegment]],
    trunk_options: Optional[Sequence[TripSegment]],
    last_mile_options: Optional[Sequence[TripSegment]] = None,
    *,
    max_trunk_samples: int = DEFAULT_MAX_TRUNK_SAMPLES,
    default_min_transfer_min: float = DEFAULT_MIN_TRANSFER_MIN,
    live_schedule_available: bool = True,
    allow_transfer_buffer_fallback: bool = False,
    direction: str = "outbound",
) -> OptimizationResult:
    """Enumerate bounded direct trunk samples with connectors and classify feasibility.

    Never fabricates train numbers or check-in cutoffs.
    """
    if not isinstance(max_trunk_samples, int) or max_trunk_samples < 1:
        raise ValueError("max_trunk_samples must be a positive integer")
    if not _is_finite_non_negative(default_min_transfer_min):
        raise ValueError("default_min_transfer_min must be a finite non-negative number")

    trunks_all = list(trunk_options or [])
    first_list: list[Optional[TripSegment]] = list(first_mile_options) if first_mile_options else [None]
    last_list: list[Optional[TripSegment]] = list(last_mile_options) if last_mile_options else [None]

    if not live_schedule_available:
        return OptimizationResult(
            status="UNVERIFIED",
            status_zh="待核验",
            direction=direction,
            live_schedule_available=False,
            fabricated_trains=0,
            confirmable_count=0,
            train_numbers=frozenset(),
            max_trunk_samples=max_trunk_samples,
            trunk_total_count=len(trunks_all),
            trunk_sampled_count=0,
            truncated=False,
            sample_scope_note="实时干线班次服务不可用，未编造任何车次，请以官方 12306/运营商时刻表为准。",
            feasible_plans=(),
            needs_check_plans=(),
            unreachable_plans=(),
            degraded_reason="live_schedule_unavailable",
        )

    if not trunks_all:
        return OptimizationResult(
            status="UNVERIFIED",
            status_zh="待核验",
            direction=direction,
            live_schedule_available=True,
            fabricated_trains=0,
            confirmable_count=0,
            train_numbers=frozenset(),
            max_trunk_samples=max_trunk_samples,
            trunk_total_count=0,
            trunk_sampled_count=0,
            truncated=False,
            sample_scope_note="未查询到符合条件的直达干线班次样本，未编造任何车次，请以官方渠道核验。",
            feasible_plans=(),
            needs_check_plans=(),
            unreachable_plans=(),
            degraded_reason="no_trunk_options",
        )

    sampled_trunks = trunks_all[:max_trunk_samples]
    truncated = len(trunks_all) > max_trunk_samples
    if truncated:
        sample_scope_note = (
            f"限直达干线样本：已采样前 {len(sampled_trunks)}/{len(trunks_all)} 条"
            f"（上限 {max_trunk_samples} 条），非全量时刻表枚举。"
        )
    else:
        sample_scope_note = (
            f"限直达干线样本：共评估 {len(sampled_trunks)} 条（上限 {max_trunk_samples} 条），"
            "票价与余票以官方渠道实时为准。"
        )

    feasible_raw: list[MultimodalPlan] = []
    needs_check_raw: list[MultimodalPlan] = []
    unreachable_raw: list[MultimodalPlan] = []

    for trunk in sampled_trunks:
        for fm in first_list:
            for lm in last_list:
                plan = _evaluate_combination(
                    fm,
                    trunk,
                    lm,
                    direction=direction,
                    default_min_transfer_min=default_min_transfer_min,
                    allow_transfer_buffer_fallback=allow_transfer_buffer_fallback,
                )
                if plan.feasibility == "reachable":
                    feasible_raw.append(plan)
                elif plan.feasibility == "needs_check":
                    needs_check_raw.append(plan)
                else:
                    unreachable_raw.append(plan)

    feasible_ranked = _mark_pareto_and_rank(feasible_raw)

    warnings: list[str] = []
    if not last_mile_options:
        warnings.append("末段接驳缺失：当前仅保留首程与干线小计，碳排与时长未包含末段。")
    if not first_mile_options:
        warnings.append("首程接驳缺失：当前仅保留干线信息，无法确认进站余量。")

    if feasible_ranked:
        status = "PARTIAL" if any(p.partial_subtotal for p in feasible_ranked) else "OK"
    elif needs_check_raw:
        status = "NEEDS_CHECK"
    else:
        status = "NO_FEASIBLE_PLAN"

    status_zh_map = {
        "OK": "已就绪",
        "PARTIAL": "部分小计",
        "NEEDS_CHECK": "待核验",
        "NO_FEASIBLE_PLAN": "无可行方案",
        "UNVERIFIED": "待核验",
        "DEGRADED": "待核验",
    }
    confirmable_count = sum(1 for p in feasible_ranked if p.bookable)
    train_numbers = frozenset(p.trunk.segment_id for p in feasible_ranked)

    return OptimizationResult(
        status=status,
        status_zh=status_zh_map.get(status, "待核验"),
        direction=direction,
        live_schedule_available=True,
        fabricated_trains=0,
        confirmable_count=confirmable_count,
        train_numbers=train_numbers,
        max_trunk_samples=max_trunk_samples,
        trunk_total_count=len(trunks_all),
        trunk_sampled_count=len(sampled_trunks),
        truncated=truncated,
        sample_scope_note=sample_scope_note,
        feasible_plans=feasible_ranked,
        needs_check_plans=tuple(needs_check_raw),
        unreachable_plans=tuple(unreachable_raw),
        warnings=tuple(warnings),
    )


def plan_return_trip(
    return_first_mile_options: Optional[Sequence[TripSegment]],
    return_trunk_options: Optional[Sequence[TripSegment]],
    return_last_mile_options: Optional[Sequence[TripSegment]] = None,
    *,
    outbound_result: Optional[OptimizationResult] = None,
    max_trunk_samples: int = DEFAULT_MAX_TRUNK_SAMPLES,
    default_min_transfer_min: float = DEFAULT_MIN_TRANSFER_MIN,
    live_schedule_available: bool = True,
    allow_transfer_buffer_fallback: bool = False,
) -> OptimizationResult:
    """Solve the return leg independently; NEVER copy outbound segments or margins."""
    base = multimodal_trip_optimizer(
        return_first_mile_options,
        return_trunk_options,
        return_last_mile_options,
        max_trunk_samples=max_trunk_samples,
        default_min_transfer_min=default_min_transfer_min,
        live_schedule_available=live_schedule_available,
        allow_transfer_buffer_fallback=allow_transfer_buffer_fallback,
        direction="return",
    )

    extra_warnings = list(base.warnings)
    if outbound_result is not None and outbound_result.feasible_plans and base.feasible_plans:
        outbound_ids = {
            seg.segment_id
            for p in outbound_result.feasible_plans
            for seg in (p.first_mile, p.trunk, p.last_mile)
            if seg is not None
        }
        return_ids = {
            seg.segment_id
            for p in base.feasible_plans
            for seg in (p.first_mile, p.trunk, p.last_mile)
            if seg is not None
        }
        reused = outbound_ids & return_ids
        if reused:
            extra_warnings.append(
                f"检测到返程输入与去程存在重复 segment_id（{sorted(reused)}），已独立重算余量，请核对返程班次。"
            )

    return OptimizationResult(
        status=base.status,
        status_zh=base.status_zh,
        direction="return",
        live_schedule_available=base.live_schedule_available,
        fabricated_trains=0,
        confirmable_count=base.confirmable_count,
        train_numbers=base.train_numbers,
        max_trunk_samples=base.max_trunk_samples,
        trunk_total_count=base.trunk_total_count,
        trunk_sampled_count=base.trunk_sampled_count,
        truncated=base.truncated,
        sample_scope_note=base.sample_scope_note,
        feasible_plans=base.feasible_plans,
        needs_check_plans=base.needs_check_plans,
        unreachable_plans=base.unreachable_plans,
        degraded_reason=base.degraded_reason,
        independent_solve=True,
        copied_from_outbound=False,
        warnings=tuple(extra_warnings),
    )


def _format_plan_card(plan: MultimodalPlan) -> dict[str, Any]:
    margin_text = (
        f"进站停检余量 {plan.first_mile_margin_min:g} 分钟"
        if plan.first_mile_margin_min is not None
        else "进站停检余量待核实（缺停检截止时刻）"
    )
    if plan.last_mile_margin_min is not None:
        margin_text += f" · 出站末段余量 {plan.last_mile_margin_min:g} 分钟"
    elif "last_mile" in plan.missing_segments:
        margin_text += " · 末段缺失（仅展示小计）"

    carbon_label_map = {
        "door_to_door_complete": "门到门全段碳排",
        "partial_first_mile_and_trunk_only": "部分小计（仅首程+干线，不含末段）",
        "partial_trunk_and_last_mile_only": "部分小计（仅干线+末段，不含首程）",
        "partial_subtotal": "部分小计（存在缺碳排路段）",
        "unverified": "碳排待核实",
    }
    return {
        "plan_id": plan.plan_id,
        "direction": plan.direction,
        "rank": plan.rank,
        "pareto_optimal": plan.pareto_optimal,
        "feasibility": plan.feasibility,
        "availability": plan.availability,
        "bookable": plan.bookable,
        "margin_summary": margin_text,
        "first_mile_margin_min": plan.first_mile_margin_min,
        "last_mile_margin_min": plan.last_mile_margin_min,
        "total_duration_min": plan.total_duration_min,
        "total_fare_cny": plan.total_fare_cny,
        "co2_kg": plan.co2_kg,
        "partial_subtotal": plan.partial_subtotal,
        "missing_segments": list(plan.missing_segments),
        "missing_evidence": list(plan.missing_evidence),
        "carbon_coverage_scope": plan.carbon_coverage_scope,
        "carbon_coverage_label": carbon_label_map.get(plan.carbon_coverage_scope, plan.carbon_coverage_scope),
        "last_service_risks": list(plan.last_service_risks),
        "connection_infeasible": plan.connection_infeasible,
        "delay_propagated_min": plan.delay_propagated_min,
        "fallback_options": [dict(opt) for opt in plan.fallback_options],
        "cross_midnight": plan.cross_midnight,
        "service_dates": list(plan.service_dates),
    }


def format_door_to_door_presentation(
    outbound: OptimizationResult,
    *,
    return_result: Optional[OptimizationResult] = None,
) -> dict[str, Any]:
    """Build D02 door-to-door presentation payload with margin, risk, and carbon scope."""
    payload: dict[str, Any] = {
        "outbound": {
            "status": outbound.status,
            "sample_scope_note": outbound.sample_scope_note,
            "fabricated_trains": outbound.fabricated_trains,
            "warnings": list(outbound.warnings),
            "feasible_cards": [_format_plan_card(p) for p in outbound.feasible_plans],
            "needs_check_cards": [_format_plan_card(p) for p in outbound.needs_check_plans],
            "unreachable_count": len(outbound.unreachable_plans),
        },
        "return_trip": None,
    }
    if return_result is not None:
        payload["return_trip"] = {
            "status": return_result.status,
            "independent_solve": return_result.independent_solve,
            "copied_from_outbound": return_result.copied_from_outbound,
            "sample_scope_note": return_result.sample_scope_note,
            "fabricated_trains": return_result.fabricated_trains,
            "warnings": list(return_result.warnings),
            "feasible_cards": [_format_plan_card(p) for p in return_result.feasible_plans],
            "needs_check_cards": [_format_plan_card(p) for p in return_result.needs_check_plans],
            "unreachable_count": len(return_result.unreachable_plans),
        }
    return payload
