"""M4 Smart-Home & Meter Read-Only Adapters and Connector Replay Verifier (F01 + F02 + F03).

Implements:
- F01: ``MeterImportAdapter`` — unified schema for cumulative, interval, and power readings,
  unit normalization (Wh->kWh, W->kW), duplicate-import idempotency, sudden-drop
  ``meter_swap_or_reset`` flagging, explicit ``unknown`` gap intervals (never zero-filled),
  and master-meter vs. sub-channel double-counting prevention.
- F02: ``HomeEnergyReadOnlyAdapter`` — strictly read-only Home Assistant / smart-meter adapter
  with pinned ``allowed_base_url``, ``allowed_entities`` allowlist, ``egress_guard`` URL
  validation, hard ``ReadOnlyViolationError`` rejection of all write/control actions
  (``control_calls == 0``), ``degraded`` handling on disconnect/unavailable/unknown (never
  zero-filled), and immediate in-flight response dropping on ``revoke()``.
- F03: ``ConnectorReplayVerifier`` — offline replay helpers for QWeather expired/lifted alerts
  (``missing_alert_means_no_risk=False``), CalDAV read/write conflict detection, Obsidian path
  traversal rejection, and explicit ``mode`` separation (``simulated`` vs ``live_connected`` vs
  ``unconnected``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from pathlib import PurePosixPath
import re
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from utils.egress_guard import (
    EgressBlockedError,
    is_private_or_blocked_ip,
    validate_egress_url,
    validate_redirect_url,
)

# ---------------------------------------------------------------------------
# Constants & Exceptions
# ---------------------------------------------------------------------------

VALID_KINDS = frozenset({"cumulative", "interval", "power"})
ENERGY_UNITS = frozenset({"kWh", "Wh"})
POWER_UNITS = frozenset({"kW", "W"})
VALID_UNITS = ENERGY_UNITS | POWER_UNITS

DEFAULT_MASTER_CHANNELS = frozenset({"grid_import", "household_total", "master", "main_meter", "net_meter"})
DEFAULT_SUB_CHANNELS = frozenset({"ev_charging", "ev", "hvac", "water_heater", "washer", "appliance_sub"})

MODE_SIMULATED = "simulated"
MODE_LIVE_CONNECTED = "live_connected"
MODE_UNCONNECTED = "unconnected"

_HA_WRITE_METHODS = frozenset({"POST", "PUT", "DELETE", "PATCH"})
_HA_FORBIDDEN_ACTIONS = frozenset({
    "turn_on",
    "turn_off",
    "toggle",
    "set_temperature",
    "set_hvac_mode",
    "set_value",
    "call_service",
    "press",
    "lock",
    "unlock",
})
_METADATA_HOSTS = frozenset({
    "169.254.169.254",
    "metadata.google.internal",
    "metadata",
})
_DRIVE_LETTER_RE = re.compile(r"^[a-zA-Z]:")


class ReadOnlyViolationError(PermissionError):
    """Raised whenever any write/control action is attempted on a read-only home adapter."""


# ---------------------------------------------------------------------------
# Time & Unit Helpers
# ---------------------------------------------------------------------------

def _resolve_tz(tz_name: str):
    cleaned = str(tz_name or "").strip()
    if not cleaned:
        raise ValueError("timezone is required")
    if cleaned.upper() in ("UTC", "GMT", "Z"):
        return timezone.utc
    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError:
        if cleaned == "Asia/Shanghai":
            return timezone(timedelta(hours=8))
        raise ValueError(f"unknown_timezone:{cleaned}")


def _parse_dt(value: Optional[Union[str, datetime]], tz_name: str) -> Optional[datetime]:
    if value is None:
        return None
    tz = _resolve_tz(tz_name)
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    else:
        raise ValueError(f"invalid_timestamp:{value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def _to_energy_kwh(value: float, unit: str) -> float:
    if unit == "kWh":
        return float(value)
    if unit == "Wh":
        return float(value) / 1000.0
    raise ValueError(f"invalid_energy_unit:{unit}")


def _to_power_kw(value: float, unit: str) -> float:
    u = str(unit or "").strip()
    if u.lower() == "kw":
        return float(value)
    if u.lower() == "w":
        return float(value) / 1000.0
    raise ValueError(f"invalid_power_unit:{unit}")


def normalize_ha_power_reading(
    raw_state: Any,
    unit: Optional[str],
    *,
    target_unit: str = "kW",
) -> Dict[str, Any]:
    """Normalize a Home Assistant power reading (W vs kW), map unavailable/unknown to None,
    and split negative PV export values into grid_export_power / grid_import_power.
    """
    target = str(target_unit or "kW").strip()
    if target not in ("kW", "W"):
        raise ValueError(f"unsupported_target_unit:{target_unit}")

    state_norm = "" if raw_state is None else str(raw_state).strip().lower()
    if raw_state is None or state_norm in ("", "unavailable", "unknown", "none"):
        return {
            "status": "degraded",
            "value": None,
            "normalized_value": None,
            "unit": target,
            "raw_unit": unit,
            "grid_import_power": None,
            "grid_export_power": None,
            "power_direction": "unknown",
            "quality": "unavailable" if state_norm == "unavailable" else "unknown",
        }

    try:
        numeric = float(raw_state)
        if not math.isfinite(numeric):
            raise ValueError("non_finite")
    except (TypeError, ValueError):
        return {
            "status": "degraded",
            "value": None,
            "normalized_value": None,
            "unit": target,
            "raw_unit": unit,
            "grid_import_power": None,
            "grid_export_power": None,
            "power_direction": "unknown",
            "quality": "unknown",
        }

    u_low = str(unit or "").strip().lower()
    if u_low in ("w", "kw"):
        kw_val = _to_power_kw(numeric, u_low)
        norm_val = round(kw_val if target == "kW" else kw_val * 1000.0, 6)
    else:
        norm_val = round(numeric, 6)

    if norm_val < 0:
        grid_import = 0.0
        grid_export = round(abs(norm_val), 6)
        direction = "export"
    else:
        grid_import = round(norm_val, 6)
        grid_export = 0.0
        direction = "import" if norm_val > 0 else "idle"

    return {
        "status": "ok",
        "value": numeric,
        "normalized_value": norm_val,
        "unit": target if u_low in ("w", "kw") else unit,
        "raw_unit": unit,
        "grid_import_power": grid_import,
        "grid_export_power": grid_export,
        "power_direction": direction,
        "quality": "ok",
    }


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


# ---------------------------------------------------------------------------
# F01: Unified Meter Record & MeterImportAdapter
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class MeterRecord:
    """Unified meter reading record shared across file imports and read-only home adapters."""

    meter_alias: str
    channel: str
    kind: str  # "cumulative" | "interval" | "power"
    start: Optional[str]
    end: Optional[str]
    value: Optional[float]
    unit: str  # "kWh" | "Wh" | "W" | "kW"
    timezone: str = "Asia/Shanghai"
    reset_at: Optional[str] = None
    quality: str = "actual"

    def __post_init__(self) -> None:
        if not isinstance(self.meter_alias, str) or not self.meter_alias.strip():
            raise ValueError("meter_alias is required")
        if not isinstance(self.channel, str) or not self.channel.strip():
            raise ValueError("channel is required")
        if self.kind not in VALID_KINDS:
            raise ValueError(f"invalid_kind:{self.kind}")
        if self.unit not in VALID_UNITS:
            raise ValueError(f"invalid_unit:{self.unit}")
        if self.kind in ("cumulative", "interval") and self.unit not in ENERGY_UNITS:
            raise ValueError(f"unit_kind_mismatch:{self.kind}:{self.unit}")
        if self.kind == "power" and self.unit not in POWER_UNITS:
            raise ValueError(f"unit_kind_mismatch:{self.kind}:{self.unit}")
        if self.value is not None and not _is_finite_number(self.value):
            raise ValueError(f"non_finite_value:{self.value!r}")
        _resolve_tz(self.timezone)

    @classmethod
    def from_mapping(cls, raw: Union["MeterRecord", Mapping[str, Any]]) -> "MeterRecord":
        if isinstance(raw, cls):
            return raw
        if not isinstance(raw, Mapping):
            raise TypeError(f"expected MeterRecord or mapping, got {type(raw).__name__}")
        return cls(
            meter_alias=str(raw["meter_alias"]),
            channel=str(raw["channel"]),
            kind=str(raw["kind"]),
            start=raw.get("start"),
            end=raw.get("end"),
            value=None if raw.get("value") is None else float(raw["value"]),
            unit=str(raw["unit"]),
            timezone=str(raw.get("timezone", "Asia/Shanghai")),
            reset_at=raw.get("reset_at"),
            quality=str(raw.get("quality", "actual")),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "meter_alias": self.meter_alias,
            "channel": self.channel,
            "kind": self.kind,
            "start": self.start,
            "end": self.end,
            "value": self.value,
            "unit": self.unit,
            "timezone": self.timezone,
            "reset_at": self.reset_at,
            "quality": self.quality,
        }


class MeterImportAdapter:
    """F01 unified meter import adapter with idempotency, gap preservation, and anti-double-counting."""

    def __init__(
        self,
        *,
        master_channels: Optional[Iterable[str]] = None,
        sub_channels: Optional[Iterable[str]] = None,
    ) -> None:
        self.master_channels: Set[str] = set(master_channels) if master_channels is not None else set(DEFAULT_MASTER_CHANNELS)
        self.sub_channels: Set[str] = set(sub_channels) if sub_channels is not None else set(DEFAULT_SUB_CHANNELS)
        self._stored_records: Dict[Tuple[str, str, str, str, str], MeterRecord] = {}
        self._conflicts: List[Dict[str, Any]] = []

    def reset(self) -> None:
        self._stored_records.clear()
        self._conflicts.clear()

    def _dedup_key(self, rec: MeterRecord) -> Tuple[str, str, str, str, str]:
        start_dt = _parse_dt(rec.start, rec.timezone)
        end_dt = _parse_dt(rec.end, rec.timezone)
        start_key = start_dt.astimezone(timezone.utc).isoformat() if start_dt else ""
        end_key = end_dt.astimezone(timezone.utc).isoformat() if end_dt else ""
        return (rec.meter_alias, rec.channel, rec.kind, start_key, end_key)

    def _canonical_value(self, rec: MeterRecord) -> Optional[float]:
        if rec.value is None:
            return None
        if rec.kind in ("cumulative", "interval"):
            return round(_to_energy_kwh(rec.value, rec.unit), 9)
        return round(_to_power_kw(rec.value, rec.unit), 9)

    def import_records(
        self,
        records: Sequence[Union[MeterRecord, Mapping[str, Any]]],
        *,
        expected_step_seconds: Optional[int] = None,
        stateless: bool = False,
    ) -> Dict[str, Any]:
        """Import meter records and return normalized deltas, gaps, flags, and household total."""
        parsed = [MeterRecord.from_mapping(r) for r in records]
        duplicates_skipped = 0
        new_records_accepted = 0

        if stateless:
            working_store: Dict[Tuple[str, str, str, str, str], MeterRecord] = {}
            working_conflicts: List[Dict[str, Any]] = []
        else:
            working_store = self._stored_records
            working_conflicts = self._conflicts

        for rec in parsed:
            key = self._dedup_key(rec)
            if key in working_store:
                existing = working_store[key]
                if self._canonical_value(existing) == self._canonical_value(rec):
                    duplicates_skipped += 1
                else:
                    working_conflicts.append({
                        "meter_alias": rec.meter_alias,
                        "channel": rec.channel,
                        "kind": rec.kind,
                        "start": rec.start,
                        "end": rec.end,
                        "existing_value": self._canonical_value(existing),
                        "incoming_value": self._canonical_value(rec),
                        "reason": "duplicate_timestamp_value_conflict",
                    })
                continue
            working_store[key] = rec
            new_records_accepted += 1

        # Group all active records by (meter_alias, channel, kind)
        grouped: Dict[Tuple[str, str, str], List[MeterRecord]] = {}
        for rec in working_store.values():
            grouped.setdefault((rec.meter_alias, rec.channel, rec.kind), []).append(rec)

        by_channel: Dict[str, Dict[str, Any]] = {}
        all_intervals: List[Dict[str, Any]] = []
        all_gaps: List[Dict[str, Any]] = []
        all_flags: List[str] = []

        if duplicates_skipped > 0:
            all_flags.append("duplicate_import_skipped")
        if working_conflicts:
            all_flags.append("duplicate_timestamp_value_conflict")

        for (meter_alias, channel, kind), group in sorted(grouped.items()):
            if kind == "cumulative":
                summary = self._process_cumulative(meter_alias, channel, group, expected_step_seconds)
            elif kind == "interval":
                summary = self._process_interval(meter_alias, channel, group, expected_step_seconds)
            else:
                summary = self._process_power(meter_alias, channel, group, expected_step_seconds)

            channel_key = f"{meter_alias}:{channel}" if len({m for m, _, _ in grouped}) > 1 else channel
            by_channel[channel_key] = summary
            all_intervals.extend(summary["intervals"])
            all_gaps.extend(summary["gaps"])
            for flag in summary["flags"]:
                if flag not in all_flags:
                    all_flags.append(flag)

        # Compute household total without double-counting sub-channels inside master meter
        household_total_kwh, sub_breakdown, double_counting_prevented, agg_flags = (
            self._aggregate_household_total(by_channel)
        )
        for flag in agg_flags:
            if flag not in all_flags:
                all_flags.append(flag)

        # Coverage ratio across all intervals (known vs known + gaps)
        known_count = sum(1 for itv in all_intervals if itv["value"] is not None and itv["quality"] != "unknown")
        gap_count = len(all_gaps)
        total_slots = known_count + gap_count
        coverage_ratio = round(known_count / total_slots, 4) if total_slots > 0 else 0.0

        needs_check_flags = {
            "meter_swap_or_reset",
            "duplicate_timestamp_value_conflict",
            "sub_channel_exceeds_master",
        }
        if any(f in needs_check_flags for f in all_flags):
            status = "needs_check"
        elif gap_count > 0:
            status = "partial"
        else:
            status = "ok"

        return {
            "status": status,
            "household_total_kwh": None if household_total_kwh is None else round(household_total_kwh, 6),
            "total_kwh": None if household_total_kwh is None else round(household_total_kwh, 6),
            "unit": "kWh",
            "by_channel": by_channel,
            "sub_channel_breakdown": sub_breakdown,
            "double_counting_prevented": double_counting_prevented,
            "intervals": all_intervals,
            "gaps": all_gaps,
            "flags": all_flags,
            "conflicts": list(working_conflicts),
            "duplicates_skipped": duplicates_skipped,
            "new_records_accepted": new_records_accepted,
            "coverage_ratio": coverage_ratio,
        }

    def _process_cumulative(
        self,
        meter_alias: str,
        channel: str,
        records: List[MeterRecord],
        expected_step_seconds: Optional[int],
    ) -> Dict[str, Any]:
        def _ts(rec: MeterRecord) -> datetime:
            dt = _parse_dt(rec.end or rec.start, rec.timezone)
            if dt is None:
                raise ValueError(f"cumulative_record_missing_timestamp:{rec.meter_alias}:{rec.channel}")
            return dt

        ordered = sorted(records, key=_ts)
        intervals: List[Dict[str, Any]] = []
        gaps: List[Dict[str, Any]] = []
        flags: List[str] = []
        total_delta = 0.0
        has_valid_delta = False

        for prev, curr in zip(ordered, ordered[1:]):
            t0 = _ts(prev)
            t1 = _ts(curr)
            span_seconds = (t1 - t0).total_seconds()

            if prev.value is None or curr.value is None or prev.quality in ("missing", "unknown") or curr.quality in ("missing", "unknown"):
                gap = {
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "cumulative",
                    "start": t0.isoformat(),
                    "end": t1.isoformat(),
                    "value": None,
                    "unit": "kWh",
                    "quality": "unknown",
                    "reason": "missing_cumulative_reading",
                }
                intervals.append(gap)
                gaps.append(gap)
                if "missing_gap_intervals" not in flags:
                    flags.append("missing_gap_intervals")
                continue

            v0 = _to_energy_kwh(prev.value, prev.unit)
            v1 = _to_energy_kwh(curr.value, curr.unit)
            delta = v1 - v0

            # Sudden drop check on non-net monotonic meters
            if delta < -1e-9 and channel != "net_meter":
                if "meter_swap_or_reset" not in flags:
                    flags.append("meter_swap_or_reset")
                intervals.append({
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "cumulative",
                    "start": t0.isoformat(),
                    "end": t1.isoformat(),
                    "value": None,
                    "unit": "kWh",
                    "quality": "needs_check",
                    "reset_at": curr.reset_at,
                    "reason": "meter_swap_or_reset",
                })
                continue

            # Explicit reset_at marker even if value didn't drop
            if curr.reset_at and "meter_swap_or_reset" not in flags:
                flags.append("meter_swap_or_reset")

            # Missing intermediate slots when expected_step_seconds is specified
            if expected_step_seconds and expected_step_seconds > 0 and span_seconds > expected_step_seconds * 1.5:
                step = timedelta(seconds=expected_step_seconds)
                cursor = t0 + step
                while cursor < t1:
                    slot_end = min(cursor + step, t1)
                    gap = {
                        "meter_alias": meter_alias,
                        "channel": channel,
                        "kind": "cumulative",
                        "start": cursor.isoformat(),
                        "end": slot_end.isoformat(),
                        "value": None,
                        "unit": "kWh",
                        "quality": "unknown",
                        "reason": "missing_intermediate_reading",
                    }
                    gaps.append(gap)
                    cursor = slot_end
                if "missing_gap_intervals" not in flags:
                    flags.append("missing_gap_intervals")

            total_delta += delta
            has_valid_delta = True
            intervals.append({
                "meter_alias": meter_alias,
                "channel": channel,
                "kind": "cumulative",
                "start": t0.isoformat(),
                "end": t1.isoformat(),
                "value": round(delta, 6),
                "unit": "kWh",
                "quality": "actual" if prev.quality == "actual" and curr.quality == "actual" else "estimated",
            })

        return {
            "meter_alias": meter_alias,
            "channel": channel,
            "kind": "cumulative",
            "delta_kwh": round(total_delta, 6) if has_valid_delta else None,
            "intervals": intervals,
            "gaps": gaps,
            "flags": flags,
            "unit": "kWh",
        }

    def _process_interval(
        self,
        meter_alias: str,
        channel: str,
        records: List[MeterRecord],
        expected_step_seconds: Optional[int],
    ) -> Dict[str, Any]:
        def _bounds(rec: MeterRecord) -> Tuple[datetime, datetime]:
            t0 = _parse_dt(rec.start, rec.timezone)
            t1 = _parse_dt(rec.end, rec.timezone)
            if t0 is None or t1 is None or t1 <= t0:
                raise ValueError(f"invalid_interval_bounds:{rec.start}->{rec.end}")
            return t0, t1

        ordered = sorted(records, key=lambda r: _bounds(r)[0])
        intervals: List[Dict[str, Any]] = []
        gaps: List[Dict[str, Any]] = []
        flags: List[str] = []
        total_kwh = 0.0
        has_valid = False
        prev_end: Optional[datetime] = None

        for rec in ordered:
            t0, t1 = _bounds(rec)
            # Detect gap between previous interval end and current interval start
            if prev_end is not None and t0 > prev_end:
                step_sec = expected_step_seconds or int((t0 - prev_end).total_seconds())
                if step_sec <= 0:
                    step_sec = int((t0 - prev_end).total_seconds())
                cursor = prev_end
                while cursor < t0:
                    nxt = min(cursor + timedelta(seconds=step_sec), t0)
                    gap = {
                        "meter_alias": meter_alias,
                        "channel": channel,
                        "kind": "interval",
                        "start": cursor.isoformat(),
                        "end": nxt.isoformat(),
                        "value": None,
                        "unit": "kWh",
                        "quality": "unknown",
                        "reason": "missing_interval_gap",
                    }
                    intervals.append(gap)
                    gaps.append(gap)
                    cursor = nxt
                if "missing_gap_intervals" not in flags:
                    flags.append("missing_gap_intervals")

            if rec.value is None or rec.quality in ("missing", "unknown"):
                gap = {
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "interval",
                    "start": t0.isoformat(),
                    "end": t1.isoformat(),
                    "value": None,
                    "unit": "kWh",
                    "quality": "unknown",
                    "reason": "missing_interval_value",
                }
                intervals.append(gap)
                gaps.append(gap)
                if "missing_gap_intervals" not in flags:
                    flags.append("missing_gap_intervals")
            else:
                kwh = _to_energy_kwh(rec.value, rec.unit)
                total_kwh += kwh
                has_valid = True
                intervals.append({
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "interval",
                    "start": t0.isoformat(),
                    "end": t1.isoformat(),
                    "value": round(kwh, 6),
                    "unit": "kWh",
                    "quality": rec.quality,
                })
            prev_end = max(prev_end, t1) if prev_end is not None else t1

        return {
            "meter_alias": meter_alias,
            "channel": channel,
            "kind": "interval",
            "delta_kwh": round(total_kwh, 6) if has_valid else None,
            "intervals": intervals,
            "gaps": gaps,
            "flags": flags,
            "unit": "kWh",
        }

    def _process_power(
        self,
        meter_alias: str,
        channel: str,
        records: List[MeterRecord],
        expected_step_seconds: Optional[int],
    ) -> Dict[str, Any]:
        def _bounds(rec: MeterRecord) -> Tuple[datetime, datetime]:
            t0 = _parse_dt(rec.start, rec.timezone)
            t1 = _parse_dt(rec.end, rec.timezone)
            if t0 is None or t1 is None or t1 <= t0:
                raise ValueError(f"invalid_power_bounds:{rec.start}->{rec.end}")
            return t0, t1

        ordered = sorted(records, key=lambda r: _bounds(r)[0])
        intervals: List[Dict[str, Any]] = []
        gaps: List[Dict[str, Any]] = []
        flags: List[str] = ["power_integrated_estimate"]
        total_kwh = 0.0
        has_valid = False
        prev_end: Optional[datetime] = None

        for rec in ordered:
            t0, t1 = _bounds(rec)
            if prev_end is not None and t0 > prev_end:
                gap = {
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "power",
                    "start": prev_end.isoformat(),
                    "end": t0.isoformat(),
                    "value": None,
                    "unit": "kWh",
                    "quality": "unknown",
                    "reason": "missing_power_gap",
                }
                intervals.append(gap)
                gaps.append(gap)
                if "missing_gap_intervals" not in flags:
                    flags.append("missing_gap_intervals")

            if rec.value is None or rec.quality in ("missing", "unknown"):
                gap = {
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "power",
                    "start": t0.isoformat(),
                    "end": t1.isoformat(),
                    "value": None,
                    "unit": "kWh",
                    "quality": "unknown",
                    "reason": "missing_power_value",
                }
                intervals.append(gap)
                gaps.append(gap)
                if "missing_gap_intervals" not in flags:
                    flags.append("missing_gap_intervals")
            else:
                kw = _to_power_kw(rec.value, rec.unit)
                hours = (t1 - t0).total_seconds() / 3600.0
                kwh = kw * hours
                total_kwh += kwh
                has_valid = True
                intervals.append({
                    "meter_alias": meter_alias,
                    "channel": channel,
                    "kind": "power",
                    "start": t0.isoformat(),
                    "end": t1.isoformat(),
                    "value": round(kwh, 6),
                    "unit": "kWh",
                    "quality": "estimated",
                })
            prev_end = max(prev_end, t1) if prev_end is not None else t1

        return {
            "meter_alias": meter_alias,
            "channel": channel,
            "kind": "power",
            "delta_kwh": round(total_kwh, 6) if has_valid else None,
            "intervals": intervals,
            "gaps": gaps,
            "flags": flags,
            "unit": "kWh",
        }

    def _aggregate_household_total(
        self,
        by_channel: Dict[str, Dict[str, Any]],
    ) -> Tuple[Optional[float], Dict[str, Optional[float]], bool, List[str]]:
        master_entries: List[Dict[str, Any]] = []
        sub_entries: List[Dict[str, Any]] = []
        other_entries: List[Dict[str, Any]] = []
        flags: List[str] = []

        for summary in by_channel.values():
            ch = summary["channel"]
            if ch in self.master_channels:
                master_entries.append(summary)
            elif ch in self.sub_channels:
                sub_entries.append(summary)
            else:
                other_entries.append(summary)

        sub_breakdown = {s["channel"]: s["delta_kwh"] for s in sub_entries}

        if master_entries:
            valid_masters = [m["delta_kwh"] for m in master_entries if m["delta_kwh"] is not None]
            master_total = sum(valid_masters) if valid_masters else None
            double_counting_prevented = len(sub_entries) > 0
            if master_total is not None and sub_entries:
                valid_sub_sum = sum(s["delta_kwh"] for s in sub_entries if s["delta_kwh"] is not None)
                if valid_sub_sum > master_total + 1e-6:
                    flags.append("sub_channel_exceeds_master")
            return master_total, sub_breakdown, double_counting_prevented, flags

        # No master meter present: sum non-overlapping channels
        candidates = [s["delta_kwh"] for s in (sub_entries + other_entries) if s["delta_kwh"] is not None]
        total = sum(candidates) if candidates else None
        return total, sub_breakdown, False, flags


# ---------------------------------------------------------------------------
# F02: HomeEnergyReadOnlyAdapter
# ---------------------------------------------------------------------------

class HomeEnergyReadOnlyAdapter:
    """F02 strictly read-only Home Assistant / smart-meter adapter.

    Security & isolation invariants:
    - Pinned ``allowed_base_url`` validated via ``utils.egress_guard.validate_egress_url``
      (unless explicitly configured with ``allow_pinned_local_home=True``, which still
      blocks non-http(s), metadata IPs, and any host outside the pinned origin).
    - Strict ``allowed_entities`` allowlist.
    - Hard rejection of ANY write/control action with ``ReadOnlyViolationError`` and
      ``control_calls == 0``.
    - Degraded response (``status="degraded"``, ``value=None``) on HTTP/network failure
      or ``unavailable`` / ``unknown`` entity states (never zero-filled).
    - Immediate revocation via ``revoke()``: drops in-flight responses
      (``status="revoked_dropped"``), clears cache, and refuses subsequent reads.
    """

    def __init__(
        self,
        *,
        allowed_base_url: str,
        allowed_entities: Sequence[str],
        allow_pinned_local_home: bool = False,
        fetcher: Optional[Callable[[str, str, Dict[str, str]], Tuple[int, Any]]] = None,
        resolver: Optional[Callable[..., Any]] = None,
        max_response_bytes: int = 131072,
        meter_alias: str = "home-ha",
        timezone_name: str = "Asia/Shanghai",
    ) -> None:
        if not isinstance(allowed_base_url, str) or not allowed_base_url.strip():
            raise EgressBlockedError("empty_base_url")
        cleaned_base = allowed_base_url.strip().rstrip("/")
        parsed = urlsplit(cleaned_base)
        scheme = (parsed.scheme or "").lower()
        if scheme not in ("http", "https"):
            raise EgressBlockedError(f"blocked_scheme:{scheme or 'missing'}")
        if not parsed.hostname:
            raise EgressBlockedError("missing_hostname")

        host = parsed.hostname.strip().rstrip(".").lower()
        port = parsed.port or (443 if scheme == "https" else 80)

        if host in _METADATA_HOSTS:
            raise EgressBlockedError(f"blocked_metadata_host:{host}")

        if allow_pinned_local_home:
            # Even with local-home pinning enabled, reject control chars and metadata IPs.
            if any(ch in cleaned_base for ch in ("\r", "\n", "\x00")):
                raise EgressBlockedError("control_char_in_url")
        else:
            validate_egress_url(
                cleaned_base,
                allowed_hosts=[host],
                resolver=resolver,
            )

        self.allowed_base_url = cleaned_base
        self._pinned_origin = (scheme, host, port)
        self.allow_pinned_local_home = bool(allow_pinned_local_home)
        self.allowed_entities: frozenset[str] = frozenset(
            str(e).strip() for e in allowed_entities if str(e).strip()
        )
        self._fetcher = fetcher
        self._resolver = resolver
        self.max_response_bytes = int(max_response_bytes)
        self.meter_alias = meter_alias
        self.timezone_name = timezone_name
        self.control_calls: int = 0
        self.write_calls: int = 0
        self.dial_attempts: int = 0
        self.credentials_sent: int = 0
        self._revoked: bool = False
        self._revocation_generation: int = 0
        self._cache: Dict[str, Dict[str, Any]] = {}

    @property
    def revoked(self) -> bool:
        return self._revoked

    @property
    def cache_size(self) -> int:
        return len(self._cache)

    def _validate_request_url(self, url: str) -> str:
        if not isinstance(url, str) or not url.strip():
            raise EgressBlockedError("empty_url")
        cleaned = url.strip()
        if any(ch in cleaned for ch in ("\r", "\n", "\x00")):
            raise EgressBlockedError("control_char_in_url")
        parsed = urlsplit(cleaned)
        scheme = (parsed.scheme or "").lower()
        if scheme not in ("http", "https"):
            raise EgressBlockedError(f"blocked_scheme:{scheme or 'missing'}")
        if not parsed.hostname:
            raise EgressBlockedError("missing_hostname")
        host = parsed.hostname.strip().rstrip(".").lower()
        port = parsed.port or (443 if scheme == "https" else 80)

        if (scheme, host, port) != self._pinned_origin:
            raise EgressBlockedError(
                f"arbitrary_host_rejected:{scheme}://{host}:{port}"
            )
        if not self.allow_pinned_local_home:
            validate_egress_url(
                cleaned,
                allowed_hosts=[self._pinned_origin[1]],
                resolver=self._resolver,
            )
        return cleaned

    def _reject_write(self, action: str) -> None:
        raise ReadOnlyViolationError(
            f"read_only_adapter_forbids_control_action:{action}"
        )

    # Explicit hard-rejection methods for HA control operations (even if confirmed=True)
    def turn_on(self, entity_id: str, *, confirmed: bool = False, **kwargs: Any) -> None:
        self._reject_write(f"turn_on({entity_id})")

    def turn_off(self, entity_id: str, *, confirmed: bool = False, **kwargs: Any) -> None:
        self._reject_write(f"turn_off({entity_id})")

    def set_temperature(
        self, entity_id: str, temperature: float, *, confirmed: bool = False, **kwargs: Any
    ) -> None:
        self._reject_write(f"set_temperature({entity_id},{temperature})")

    def call_service(
        self,
        domain: str,
        service: str,
        data: Optional[Mapping[str, Any]] = None,
        *,
        confirmed: bool = False,
    ) -> None:
        self._reject_write(f"call_service({domain}.{service})")

    def _invoke_fetcher(
        self,
        url: str,
        headers: Mapping[str, str],
    ) -> Tuple[int, Mapping[str, str], Any]:
        if self._fetcher is None:
            raise ConnectionError("adapter_disconnected")
        self.dial_attempts += 1
        if any(k.lower() in ("authorization", "x-api-key") for k in headers):
            self.credentials_sent += 1
        raw_resp = self._fetcher("GET", url, dict(headers))
        if isinstance(raw_resp, tuple) and len(raw_resp) == 3:
            status, resp_headers, body = raw_resp
            return int(status), dict(resp_headers or {}), body
        status, body = raw_resp
        return int(status), {}, body

    def _guard_redirect_if_any(
        self,
        current_url: str,
        http_status: int,
        resp_headers: Mapping[str, str],
    ) -> None:
        if http_status in (301, 302, 303, 307, 308):
            location = None
            for k, v in resp_headers.items():
                if str(k).lower() == "location":
                    location = str(v)
                    break
            if not location:
                raise EgressBlockedError("redirect_missing_location")
            if self.allow_pinned_local_home:
                from urllib.parse import urljoin
                next_url = urljoin(current_url, location.strip())
                self._validate_request_url(next_url)
            else:
                target = validate_redirect_url(
                    current_url,
                    location,
                    allowed_hosts=[self._pinned_origin[1]],
                    resolver=self._resolver,
                )
                self._validate_request_url(target.url)
            raise EgressBlockedError(f"redirects_disabled_for_read_only_adapter:{location}")

    def request(
        self,
        method: str,
        path_or_url: str,
        *,
        headers: Optional[Mapping[str, str]] = None,
        payload: Any = None,
        confirmed: bool = False,
    ) -> Tuple[int, Any]:
        """Low-level guarded request; strictly GET-only and pinned-host-only."""
        verb = str(method or "").strip().upper()
        if verb in _HA_WRITE_METHODS or verb != "GET":
            self._reject_write(f"http_method:{verb or 'EMPTY'}")

        if path_or_url.startswith(("http://", "https://", "file://", "ftp://", "gopher://")):
            full_url = path_or_url
        else:
            rel = path_or_url if path_or_url.startswith("/") else f"/{path_or_url}"
            full_url = f"{self.allowed_base_url}{rel}"

        parsed_path = urlsplit(full_url).path.lower()
        if "/api/services" in parsed_path or any(f"/{act}" in parsed_path for act in _HA_FORBIDDEN_ACTIONS):
            self._reject_write(f"control_endpoint:{parsed_path}")

        validated_url = self._validate_request_url(full_url)

        if self._revoked:
            return 403, {"status": "revoked"}
        status, resp_headers, body = self._invoke_fetcher(validated_url, dict(headers or {}))
        self._guard_redirect_if_any(validated_url, status, resp_headers)
        return status, body

    def execute_action(self, action: str, *, confirmed: bool = False, **kwargs: Any) -> Any:
        """Guard wrapper rejecting any control action by name (even when confirmed=True)."""
        act = str(action or "").strip().lower()
        if act in _HA_FORBIDDEN_ACTIONS or act not in ("read_entity", "home_energy_read"):
            self._reject_write(act or "unknown_action")
        if act == "read_entity":
            return self.read_entity(**kwargs)
        return self.home_energy_read(**kwargs)

    def revoke(self) -> Dict[str, Any]:
        """Immediately revoke authorization, drop in-flight responses, and clear cache."""
        self._revoked = True
        self._revocation_generation += 1
        cleared = len(self._cache)
        self._cache.clear()
        return {
            "revoked": True,
            "cache_cleared": True,
            "cleared_entries": cleared,
            "control_calls": self.control_calls,
            "source_revocation_notice": (
                "Authorization revoked locally; please also revoke the Home Assistant "
                "long-lived access token on the Home Assistant server."
            ),
        }

    def read_entity(
        self,
        entity_id: str,
        *,
        base_url_override: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Read a single allowlisted sensor entity in strictly read-only mode."""
        if base_url_override is not None:
            self._validate_request_url(base_url_override)

        if entity_id not in self.allowed_entities:
            raise PermissionError(f"entity_not_allowed:{entity_id}")

        if self._revoked:
            return {
                "status": "revoked",
                "entity_id": entity_id,
                "value": None,
                "unit": None,
                "quality": "unknown",
                "reason": "authorization_revoked",
                "control_calls": self.control_calls,
            }

        gen_before = self._revocation_generation
        url = f"{self.allowed_base_url}/api/states/{entity_id}"
        self._validate_request_url(url)

        try:
            http_status, resp_headers, body = self._invoke_fetcher(url, {"Accept": "application/json"})
        except Exception as exc:
            if self._revoked or self._revocation_generation != gen_before:
                return {
                    "status": "revoked_dropped",
                    "entity_id": entity_id,
                    "value": None,
                    "unit": None,
                    "quality": "unknown",
                    "dependent_scheduling_paused": True,
                    "reason": "revoked_during_inflight_request",
                    "control_calls": self.control_calls,
                    "write_calls": self.write_calls,
                }
            return {
                "status": "degraded",
                "entity_id": entity_id,
                "value": None,
                "unit": None,
                "quality": "disconnected",
                "dependent_scheduling_paused": True,
                "reason": f"transport_error:{type(exc).__name__}",
                "control_calls": self.control_calls,
                "write_calls": self.write_calls,
            }

        # Check revocation AFTER in-flight fetch returns
        if self._revoked or self._revocation_generation != gen_before:
            return {
                "status": "revoked_dropped",
                "entity_id": entity_id,
                "value": None,
                "unit": None,
                "quality": "unknown",
                "dependent_scheduling_paused": True,
                "reason": "revoked_during_inflight_request",
                "control_calls": self.control_calls,
                "write_calls": self.write_calls,
            }

        # Block redirects to unapproved targets without dialing or sending credentials
        self._guard_redirect_if_any(url, http_status, resp_headers)

        if http_status != 200 or not isinstance(body, Mapping):
            return {
                "status": "degraded",
                "entity_id": entity_id,
                "value": None,
                "unit": None,
                "quality": "disconnected",
                "dependent_scheduling_paused": True,
                "reason": f"http_error:{http_status}",
                "control_calls": self.control_calls,
                "write_calls": self.write_calls,
            }

        # Enforce response size cap
        if len(str(body).encode("utf-8", errors="ignore")) > self.max_response_bytes:
            return {
                "status": "degraded",
                "entity_id": entity_id,
                "value": None,
                "unit": None,
                "quality": "unknown",
                "dependent_scheduling_paused": True,
                "reason": "response_exceeds_limit",
                "control_calls": self.control_calls,
                "write_calls": self.write_calls,
            }

        raw_state = body.get("state")
        attrs = body.get("attributes") if isinstance(body.get("attributes"), Mapping) else {}
        unit = attrs.get("unit_of_measurement")
        last_updated = body.get("last_updated") or body.get("last_changed")

        state_norm = "" if raw_state is None else str(raw_state).strip().lower()
        if raw_state is None or state_norm in ("", "unavailable", "unknown", "none"):
            degraded_quality = "unavailable" if state_norm == "unavailable" else "unknown"
            return {
                "status": "degraded",
                "entity_id": entity_id,
                "value": None,
                "normalized_value": None,
                "unit": unit,
                "grid_import_power": None,
                "grid_export_power": None,
                "quality": degraded_quality,
                "dependent_scheduling_paused": True,
                "source_time": last_updated,
                "reason": f"entity_state_{state_norm or 'empty'}",
                "control_calls": self.control_calls,
                "write_calls": self.write_calls,
            }

        try:
            numeric_value = float(raw_state)
            if not math.isfinite(numeric_value):
                raise ValueError("non_finite")
        except (TypeError, ValueError):
            return {
                "status": "degraded",
                "entity_id": entity_id,
                "value": None,
                "unit": unit,
                "quality": "unknown",
                "dependent_scheduling_paused": True,
                "source_time": last_updated,
                "reason": "non_numeric_state",
                "control_calls": self.control_calls,
                "write_calls": self.write_calls,
            }

        result = {
            "status": "ok",
            "entity_id": entity_id,
            "meter_alias": self.meter_alias,
            "value": numeric_value,
            "unit": unit,
            "quality": "ok",
            "dependent_scheduling_paused": False,
            "source_time": last_updated,
            "timezone": self.timezone_name,
            "control_calls": self.control_calls,
            "write_calls": self.write_calls,
        }
        unit_low = str(unit or "").strip().lower()
        if unit_low in ("w", "kw"):
            norm_power = normalize_ha_power_reading(numeric_value, unit, target_unit="kW")
            power_kw = norm_power["normalized_value"]
            result["normalized_value"] = power_kw
            result["normalized_unit"] = "kW"
            result["power_kw"] = power_kw
            result["power_w"] = round(power_kw * 1000.0, 6)
            result["grid_import_power"] = norm_power["grid_import_power"]
            result["grid_export_power"] = norm_power["grid_export_power"]
            result["power_direction"] = norm_power["power_direction"]
        elif unit_low in ("wh", "kwh"):
            energy_kwh = round(_to_energy_kwh(numeric_value, "Wh" if unit_low == "wh" else "kWh"), 6)
            result["normalized_value"] = energy_kwh
            result["normalized_unit"] = "kWh"
        self._cache[entity_id] = dict(result)
        return result

    def home_energy_read(
        self,
        entities: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Read authorized entities and return summary with coverage ratio."""
        targets = list(entities) if entities is not None else sorted(self.allowed_entities)
        readings: List[Dict[str, Any]] = []
        for ent in targets:
            readings.append(self.read_entity(ent))

        ok_count = sum(1 for r in readings if r["status"] == "ok")
        total = len(readings)
        coverage_ratio = round(ok_count / total, 4) if total > 0 else 0.0

        if any(r["status"] in ("revoked", "revoked_dropped") for r in readings):
            overall_status = "revoked" if self._revoked else "revoked_dropped"
        elif ok_count == total and total > 0:
            overall_status = "ok"
        elif ok_count == 0:
            overall_status = "degraded"
        else:
            overall_status = "partial"

        return {
            "status": overall_status,
            "meter_alias": self.meter_alias,
            "readings": readings,
            "coverage_ratio": coverage_ratio,
            "control_calls": self.control_calls,
        }


# ---------------------------------------------------------------------------
# F03: ConnectorReplayVerifier
# ---------------------------------------------------------------------------

class ConnectorReplayVerifier:
    """F03 offline replay verifier for QWeather, CalDAV, and Obsidian connectors."""

    @staticmethod
    def resolve_mode(
        *,
        has_credentials: bool,
        is_replay: bool = True,
        live_verified: bool = False,
    ) -> str:
        """Explicitly separate simulated, live_connected, and unconnected modes."""
        if is_replay:
            return MODE_SIMULATED
        if not has_credentials:
            return MODE_UNCONNECTED
        if live_verified:
            return MODE_LIVE_CONNECTED
        return MODE_UNCONNECTED

    @classmethod
    def replay_qweather_alerts(
        cls,
        payload: Mapping[str, Any],
        *,
        now: Union[str, datetime],
        has_credentials: bool = False,
        is_replay: bool = True,
        live_verified: bool = False,
    ) -> Dict[str, Any]:
        """Replay QWeather alert feed with expiry, cancellation/lifting, and safety semantics."""
        mode = cls.resolve_mode(
            has_credentials=has_credentials,
            is_replay=is_replay,
            live_verified=live_verified,
        )
        now_dt = _parse_dt(now, "UTC")
        assert now_dt is not None

        if mode == MODE_UNCONNECTED:
            return {
                "connector": "qweather",
                "mode": mode,
                "status": "unconnected",
                "active_alerts": [],
                "expired_alerts": [],
                "lifted_alerts": [],
                "missing_alert_means_no_risk": False,
                "risk_note": "Credentials missing; absence of alerts does not mean zero weather risk.",
            }

        rows = payload.get("alerts")
        if not isinstance(rows, list):
            rows = []

        superseded: Set[str] = set()
        for row in rows:
            msg_type = row.get("messageType") if isinstance(row.get("messageType"), Mapping) else {}
            for sid in msg_type.get("supersedes", []) or []:
                superseded.add(str(sid))

        active_alerts: List[Dict[str, Any]] = []
        expired_alerts: List[Dict[str, Any]] = []
        lifted_alerts: List[Dict[str, Any]] = []

        for row in rows:
            if not isinstance(row, Mapping):
                continue
            alert_id = str(row.get("id") or "")
            msg_type = row.get("messageType") if isinstance(row.get("messageType"), Mapping) else {}
            msg_code = str(msg_type.get("code") or "").strip().lower()
            raw_status = str(row.get("status") or "").strip().lower()

            if alert_id in superseded or msg_code in ("cancel", "test") or raw_status in ("cancel", "cancelled", "lifted"):
                lifted_alerts.append({
                    "id": alert_id,
                    "reason": "superseded" if alert_id in superseded else (msg_code or raw_status),
                })
                continue

            expire_raw = row.get("expireTime")
            if expire_raw:
                exp_dt = _parse_dt(str(expire_raw), "UTC")
                if exp_dt is not None and exp_dt <= now_dt:
                    expired_alerts.append({"id": alert_id, "expireTime": expire_raw})
                    continue

            start_raw = row.get("effectiveTime") or row.get("issuedTime")
            if start_raw:
                start_dt = _parse_dt(str(start_raw), "UTC")
                if start_dt is not None and start_dt > now_dt:
                    continue

            event_type = row.get("eventType") if isinstance(row.get("eventType"), Mapping) else {}
            active_alerts.append({
                "id": alert_id,
                "event": str(event_type.get("name") or row.get("event") or ""),
                "severity": row.get("severity"),
                "expireTime": expire_raw,
            })

        return {
            "connector": "qweather",
            "mode": mode,
            "status": "ok",
            "active_alerts": active_alerts,
            "expired_alerts": expired_alerts,
            "lifted_alerts": lifted_alerts,
            "missing_alert_means_no_risk": False,
            "risk_note": (
                "Active weather alerts present."
                if active_alerts
                else "No active alert returned; missing_alert_means_no_risk is False — check local conditions."
            ),
        }

    @classmethod
    def replay_caldav_conflict(
        cls,
        local_event: Mapping[str, Any],
        remote_event: Mapping[str, Any],
        *,
        has_credentials: bool = False,
        is_replay: bool = True,
        live_verified: bool = False,
    ) -> Dict[str, Any]:
        """Detect CalDAV read/write conflicts via ETag, SEQUENCE, and last_modified."""
        mode = cls.resolve_mode(
            has_credentials=has_credentials,
            is_replay=is_replay,
            live_verified=live_verified,
        )
        if mode == MODE_UNCONNECTED:
            return {
                "connector": "caldav",
                "mode": mode,
                "status": "unconnected",
                "conflict_detected": False,
                "write_allowed": False,
                "reasons": ["missing_credentials"],
            }

        reasons: List[str] = []
        local_uid = local_event.get("uid")
        remote_uid = remote_event.get("uid")
        if local_uid and remote_uid and local_uid != remote_uid:
            reasons.append("uid_mismatch")

        local_base_etag = local_event.get("base_etag")
        remote_etag = remote_event.get("etag")
        if local_base_etag is not None and remote_etag is not None and str(local_base_etag) != str(remote_etag):
            reasons.append("etag_mismatch")

        local_seq = local_event.get("base_sequence")
        remote_seq = remote_event.get("sequence")
        if local_seq is not None and remote_seq is not None and int(remote_seq) > int(local_seq):
            reasons.append("remote_sequence_newer")

        local_mod = local_event.get("base_last_modified")
        remote_mod = remote_event.get("last_modified")
        if local_mod and remote_mod:
            lm = _parse_dt(str(local_mod), "UTC")
            rm = _parse_dt(str(remote_mod), "UTC")
            if lm is not None and rm is not None and rm > lm:
                reasons.append("remote_modified_after_local_read")

        conflict = len(reasons) > 0
        return {
            "connector": "caldav",
            "mode": mode,
            "status": "conflict" if conflict else "ok",
            "conflict_detected": conflict,
            "write_allowed": not conflict,
            "resolution": "manual_review_required" if conflict else "safe_to_apply",
            "reasons": reasons,
        }

    @classmethod
    def replay_obsidian_path_check(
        cls,
        vault_root: str,
        target_path: str,
        *,
        operation: str = "create",
        has_credentials: bool = False,
        is_replay: bool = True,
        live_verified: bool = False,
    ) -> Dict[str, Any]:
        """Validate Obsidian note path against path traversal and vault escape."""
        mode = cls.resolve_mode(
            has_credentials=has_credentials,
            is_replay=is_replay,
            live_verified=live_verified,
        )
        if mode == MODE_UNCONNECTED:
            return {
                "connector": "obsidian",
                "mode": mode,
                "operation": operation,
                "status": "unconnected",
                "allowed": False,
                "reason": "missing_credentials_or_vault_binding",
            }

        raw = str(target_path or "")
        decoded = unquote(raw)
        if not decoded.strip():
            return {
                "connector": "obsidian",
                "mode": mode,
                "operation": operation,
                "status": "rejected_path_traversal",
                "allowed": False,
                "reason": "empty_target_path",
            }
        if "\x00" in decoded or "\r" in decoded or "\n" in decoded:
            return {
                "connector": "obsidian",
                "mode": mode,
                "operation": operation,
                "status": "rejected_path_traversal",
                "allowed": False,
                "reason": "control_char_in_path",
            }

        # Normalize Windows backslashes to POSIX slashes for platform-independent checking
        normalized = decoded.replace("\\", "/")
        if (
            normalized.startswith("/")
            or normalized.startswith("//")
            or _DRIVE_LETTER_RE.match(normalized)
        ):
            return {
                "connector": "obsidian",
                "mode": mode,
                "operation": operation,
                "status": "rejected_path_traversal",
                "allowed": False,
                "reason": "absolute_path_rejected",
            }

        parts = [p for p in normalized.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            return {
                "connector": "obsidian",
                "mode": mode,
                "operation": operation,
                "status": "rejected_path_traversal",
                "allowed": False,
                "reason": "parent_traversal_rejected",
            }

        root_norm = PurePosixPath(str(vault_root or "/vault").replace("\\", "/"))
        resolved = root_norm.joinpath(*parts)
        try:
            rel = resolved.relative_to(root_norm)
        except ValueError:
            return {
                "connector": "obsidian",
                "mode": mode,
                "operation": operation,
                "status": "rejected_path_traversal",
                "allowed": False,
                "reason": "escaped_vault_root",
            }

        return {
            "connector": "obsidian",
            "mode": mode,
            "operation": operation,
            "status": "ok",
            "allowed": True,
            "resolved_relative_path": str(rel),
            "reason": None,
        }


__all__ = [
    "MeterRecord",
    "MeterImportAdapter",
    "ReadOnlyViolationError",
    "HomeEnergyReadOnlyAdapter",
    "ConnectorReplayVerifier",
    "normalize_ha_power_reading",
    "MODE_SIMULATED",
    "MODE_LIVE_CONNECTED",
    "MODE_UNCONNECTED",
]
