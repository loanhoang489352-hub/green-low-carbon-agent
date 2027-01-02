"""Personal carbon account service with evidence versioning, idempotency, and deduplication.

Implements M2 (C02 Ledger Evidence & Versioning + C03 Personal Carbon Account):
- Strict user_id isolation and SQLite persistence (file path or :memory:).
- Strong idempotency via (user_id, idempotency_key): identical payload replays safely;
  conflicting payload raises IdempotencyConflictError without overwriting.
- Physical separation of verified_co2e_kg (metered/bill_verified/external_verified)
  vs self_reported_co2e_kg (self_reported/checkin/estimated).
- Multi-source same-activity deduplication (master_meter, sub_daily, ev_home_charger)
  and EV home-charging vs EV commute double-counting guard.
- Immutable factor_version locking via carbon.accounting.resolve_factor and
  build_factor_receipt, with linked recalculation (supersedes) and soft withdrawal.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
import uuid

from carbon.accounting import (
    ELECTRICITY_CO2_BOUNDARY,
    ELECTRICITY_LIFECYCLE_BOUNDARY,
    FACTOR_VERSION_HISTORY_NOTE,
    build_factor_receipt,
    resolve_factor,
    validate_nonnegative_amount,
)


VERIFIED_EVIDENCE_TYPES = frozenset({"metered", "bill_verified", "external_verified"})
SELF_REPORTED_EVIDENCE_TYPES = frozenset({"self_reported", "checkin", "estimated"})
ALL_EVIDENCE_TYPES = VERIFIED_EVIDENCE_TYPES | SELF_REPORTED_EVIDENCE_TYPES

ELECTRICITY_ACTIVITIES = frozenset(
    {
        "electricity",
        "electricity_consumption",
        "electricity_saving",
        "ev_charging",
        "ev_home_charging",
        "ev_commute",
    }
)

MASTER_METER_CHANNELS = frozenset({"master_meter", "utility_bill", "master_bill"})
SUB_DAILY_CHANNELS = frozenset({"sub_daily", "daily_meter", "smart_meter_daily"})
EV_HOME_CHARGER_CHANNELS = frozenset({"ev_home_charger", "home_ev_charger"})
EV_COMMUTE_CHANNELS = frozenset({"ev_commute_trip", "ev_commute"})

_RECONCILIATION_TOL_KWH = 1e-6


class IdempotencyConflictError(ValueError):
    """Raised when (user_id, idempotency_key) is reused with a different payload."""


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _require_nonempty_str(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _normalize_optional_str(value: Any, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string or None")
    stripped = value.strip()
    return stripped or None


def _derive_period_key(
    period_key: Optional[str],
    period_start: Optional[str],
    period_end: Optional[str],
) -> Optional[str]:
    if period_key:
        return period_key
    if period_start and period_end:
        return f"{period_start}..{period_end}"
    if period_start:
        return period_start
    return None


def _canonical_digest(payload: Dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _classify_evidence_tier(evidence_type: str) -> str:
    if evidence_type in VERIFIED_EVIDENCE_TYPES:
        return "verified"
    if evidence_type in SELF_REPORTED_EVIDENCE_TYPES:
        return "self_reported"
    raise ValueError(
        f"Unsupported evidence_type '{evidence_type}'. "
        f"Expected one of: {sorted(ALL_EVIDENCE_TYPES)}"
    )


class PersonalCarbonAccountService:
    """SQLite-backed personal carbon account service with strict user isolation."""

    def __init__(self, db_path: Optional[Union[str, Path]] = ":memory:") -> None:
        self.db_path = ":memory:" if db_path is None else str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "PersonalCarbonAccountService":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _init_schema(self) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS personal_carbon_records (
                    record_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    household_id TEXT NOT NULL,
                    activity_type TEXT NOT NULL,
                    channel TEXT NOT NULL,
                    period_start TEXT,
                    period_end TEXT,
                    period_key TEXT,
                    timezone TEXT NOT NULL DEFAULT 'Asia/Shanghai',
                    evidence_type TEXT NOT NULL,
                    evidence_tier TEXT NOT NULL,
                    record_kind TEXT NOT NULL DEFAULT 'original',
                    supersedes TEXT,
                    included_in_master_meter INTEGER NOT NULL DEFAULT 0,
                    charging_energy_kwh REAL,
                    linked_charging_ref TEXT,
                    quantity REAL NOT NULL,
                    unit TEXT NOT NULL,
                    region TEXT NOT NULL DEFAULT '全国',
                    reference_year INTEGER,
                    boundary TEXT NOT NULL,
                    gas TEXT NOT NULL,
                    factor_id TEXT,
                    factor_version TEXT,
                    factor_value REAL,
                    source TEXT,
                    source_doc TEXT,
                    source_url TEXT,
                    version_history_note TEXT,
                    emission_kg REAL NOT NULL,
                    receipt_digest TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    recorded_at TEXT NOT NULL,
                    withdrawn_at TEXT,
                    withdraw_reason TEXT,
                    UNIQUE(user_id, idempotency_key)
                )
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pca_user_period
                ON personal_carbon_records(user_id, household_id, period_key)
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_pca_user_supersedes
                ON personal_carbon_records(user_id, supersedes)
                """
            )

    @staticmethod
    def _row_to_dict(row: sqlite3.Row, *, created: Optional[bool] = None) -> Dict[str, Any]:
        record: Dict[str, Any] = {
            "record_id": row["record_id"],
            "user_id": row["user_id"],
            "idempotency_key": row["idempotency_key"],
            "payload_digest": row["payload_digest"],
            "household_id": row["household_id"],
            "activity_type": row["activity_type"],
            "channel": row["channel"],
            "period_start": row["period_start"],
            "period_end": row["period_end"],
            "period_key": row["period_key"],
            "timezone": row["timezone"],
            "evidence_type": row["evidence_type"],
            "evidence_tier": row["evidence_tier"],
            "record_kind": row["record_kind"],
            "supersedes": row["supersedes"],
            "included_in_master_meter": bool(row["included_in_master_meter"]),
            "charging_energy_kwh": row["charging_energy_kwh"],
            "linked_charging_ref": row["linked_charging_ref"],
            "quantity": row["quantity"],
            "unit": row["unit"],
            "region": row["region"],
            "reference_year": row["reference_year"],
            "boundary": row["boundary"],
            "gas": row["gas"],
            "factor_id": row["factor_id"],
            "factor_version": row["factor_version"],
            "factor_value": row["factor_value"],
            "source": row["source"],
            "source_doc": row["source_doc"],
            "source_url": row["source_url"],
            "version_history_note": row["version_history_note"],
            "emission_kg": row["emission_kg"],
            "co2e_kg": row["emission_kg"],
            "receipt_digest": row["receipt_digest"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "recorded_at": row["recorded_at"],
            "withdrawn_at": row["withdrawn_at"],
            "withdraw_reason": row["withdraw_reason"],
        }
        if created is not None:
            record["created"] = created
        return record

    def record_activity(
        self,
        *,
        user_id: str,
        idempotency_key: str,
        activity_type: str,
        quantity: float,
        unit: str = "kWh",
        evidence_type: str = "metered",
        channel: str = "master_meter",
        household_id: Optional[str] = None,
        period_key: Optional[str] = None,
        period_start: Optional[str] = None,
        period_end: Optional[str] = None,
        timezone_name: str = "Asia/Shanghai",
        region: str = "全国",
        reference_year: Optional[int] = None,
        boundary: str = ELECTRICITY_CO2_BOUNDARY,
        as_of: Optional[str] = None,
        factor_version: Optional[str] = None,
        included_in_master_meter: bool = False,
        charging_energy_kwh: Optional[float] = None,
        linked_charging_ref: Optional[str] = None,
        co2e_kg: Optional[float] = None,
        custom_factor_value: Optional[float] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Record an activity with strong idempotency and immutable factor version locking."""
        uid = _require_nonempty_str(user_id, "user_id")
        idem_key = _require_nonempty_str(idempotency_key, "idempotency_key")
        act = _require_nonempty_str(activity_type, "activity_type").lower()
        unit_clean = _require_nonempty_str(unit, "unit")
        ev_type = _require_nonempty_str(evidence_type, "evidence_type").lower()
        ev_tier = _classify_evidence_tier(ev_type)
        chan = _require_nonempty_str(channel, "channel").lower()
        hh_id = _normalize_optional_str(household_id, "household_id") or f"household:{uid}"
        p_start = _normalize_optional_str(period_start, "period_start")
        p_end = _normalize_optional_str(period_end, "period_end")
        p_key = _derive_period_key(_normalize_optional_str(period_key, "period_key"), p_start, p_end)
        tz_clean = _require_nonempty_str(timezone_name, "timezone_name")
        reg_clean = _require_nonempty_str(region, "region")
        if not isinstance(included_in_master_meter, bool):
            raise ValueError("included_in_master_meter must be a boolean")

        qty = validate_nonnegative_amount(quantity, "quantity")
        chg_kwh = (
            validate_nonnegative_amount(charging_energy_kwh, "charging_energy_kwh")
            if charging_energy_kwh is not None
            else None
        )
        link_ref = _normalize_optional_str(linked_charging_ref, "linked_charging_ref")
        meta = dict(metadata or {})

        # Resolve emission and immutable factor receipt.
        use_electricity_factor = (
            unit_clean.lower() == "kwh"
            or act in ELECTRICITY_ACTIVITIES
            or factor_version is not None
        )
        kwh_for_receipt = (
            chg_kwh
            if (chan in EV_COMMUTE_CHANNELS and chg_kwh is not None and unit_clean.lower() != "kwh")
            else qty
        )
        if custom_factor_value is not None and co2e_kg is None:
            fv = validate_nonnegative_amount(custom_factor_value, "custom_factor_value")
            factor_id = f"custom:{factor_version or 'fixed'}"
            locked_version = _normalize_optional_str(factor_version, "factor_version") or "custom_fixed"
            locked_value = fv
            locked_region = reg_clean
            locked_ref_year = reference_year
            locked_boundary = boundary
            locked_gas = "CO2e" if boundary == ELECTRICITY_LIFECYCLE_BOUNDARY else "CO2"
            locked_source = meta.get("source") or "custom_fixed_factor"
            locked_source_doc = meta.get("source_doc")
            locked_source_url = meta.get("source_url")
            locked_history_note = FACTOR_VERSION_HISTORY_NOTE
            emission_kg = round(kwh_for_receipt * fv, 8)
            receipt_digest = _canonical_digest(
                {
                    "user_id": uid,
                    "idempotency_key": idem_key,
                    "kwh": kwh_for_receipt,
                    "factor_version": locked_version,
                    "factor_value": locked_value,
                    "emission_kg": emission_kg,
                    "boundary": locked_boundary,
                }
            )
        elif use_electricity_factor and co2e_kg is None:
            resolved = resolve_factor(
                activity="electricity",
                region=reg_clean,
                reference_year=reference_year,
                boundary=boundary,
                as_of=as_of,
                pinned_version=factor_version,
            )
            if resolved["value"] is None:
                raise ValueError(f"Cannot resolve electricity factor: {resolved['selection_reason']}")
            receipt = build_factor_receipt(
                bill_id=f"{uid}:{hh_id}:{p_key or 'unspecified'}:{chan}:{idem_key}",
                kwh=kwh_for_receipt,
                pinned_version=resolved["factor_version"],
                region=resolved["region"],
                boundary=resolved["boundary"],
                idempotency_key=idem_key,
            )
            factor_id = receipt.factor_id
            locked_version = receipt.factor_version
            locked_value = receipt.factor_value
            locked_region = receipt.region
            locked_ref_year = receipt.reference_year
            locked_boundary = receipt.boundary
            locked_gas = receipt.gas
            locked_source = receipt.source
            locked_source_doc = receipt.source_doc
            locked_source_url = receipt.source_url
            locked_history_note = receipt.version_history_note
            emission_kg = receipt.emission_kg
            receipt_digest = receipt.digest
        else:
            if co2e_kg is None:
                raise ValueError("co2e_kg is required for non-electricity activities without a registered factor")
            emission_kg = round(validate_nonnegative_amount(co2e_kg, "co2e_kg"), 8)
            factor_id = None
            locked_version = _normalize_optional_str(factor_version, "factor_version")
            locked_value = None
            locked_region = reg_clean
            locked_ref_year = reference_year
            locked_boundary = boundary
            locked_gas = "CO2e" if boundary == ELECTRICITY_LIFECYCLE_BOUNDARY else "CO2"
            locked_source = meta.get("source")
            locked_source_doc = meta.get("source_doc")
            locked_source_url = meta.get("source_url")
            locked_history_note = FACTOR_VERSION_HISTORY_NOTE
            receipt_digest = _canonical_digest(
                {
                    "user_id": uid,
                    "idempotency_key": idem_key,
                    "activity_type": act,
                    "quantity": qty,
                    "unit": unit_clean,
                    "emission_kg": emission_kg,
                    "boundary": locked_boundary,
                    "evidence_type": ev_type,
                }
            )

        payload_digest = _canonical_digest(
            {
                "household_id": hh_id,
                "activity_type": act,
                "channel": chan,
                "period_start": p_start,
                "period_end": p_end,
                "period_key": p_key,
                "timezone": tz_clean,
                "evidence_type": ev_type,
                "included_in_master_meter": included_in_master_meter,
                "charging_energy_kwh": chg_kwh,
                "linked_charging_ref": link_ref,
                "quantity": qty,
                "unit": unit_clean,
                "region": locked_region,
                "reference_year": locked_ref_year,
                "boundary": locked_boundary,
                "factor_version": locked_version,
                "emission_kg": emission_kg,
                "metadata": meta,
            }
        )

        with self._lock:
            existing = self._conn.execute(
                """
                SELECT * FROM personal_carbon_records
                WHERE user_id = ? AND idempotency_key = ?
                """,
                (uid, idem_key),
            ).fetchone()
            if existing is not None:
                if existing["payload_digest"] != payload_digest:
                    raise IdempotencyConflictError(
                        f"Idempotency key '{idem_key}' for user '{uid}' already exists with a different payload"
                    )
                return self._row_to_dict(existing, created=False)

            record_id = f"pcr-{uuid.uuid4().hex[:16]}"
            recorded_at = _utc_now_iso()
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO personal_carbon_records (
                        record_id, user_id, idempotency_key, payload_digest,
                        household_id, activity_type, channel,
                        period_start, period_end, period_key, timezone,
                        evidence_type, evidence_tier, record_kind, supersedes,
                        included_in_master_meter, charging_energy_kwh, linked_charging_ref,
                        quantity, unit, region, reference_year, boundary, gas,
                        factor_id, factor_version, factor_value,
                        source, source_doc, source_url, version_history_note,
                        emission_kg, receipt_digest, metadata_json, recorded_at
                    ) VALUES (
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, 'original', NULL,
                        ?, ?, ?,
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?
                    )
                    """,
                    (
                        record_id, uid, idem_key, payload_digest,
                        hh_id, act, chan,
                        p_start, p_end, p_key, tz_clean,
                        ev_type, ev_tier,
                        int(included_in_master_meter), chg_kwh, link_ref,
                        qty, unit_clean, locked_region, locked_ref_year, locked_boundary, locked_gas,
                        factor_id, locked_version, locked_value,
                        locked_source, locked_source_doc, locked_source_url, locked_history_note,
                        emission_kg, receipt_digest, json.dumps(meta, ensure_ascii=False, sort_keys=True),
                        recorded_at,
                    ),
                )
            inserted = self._conn.execute(
                "SELECT * FROM personal_carbon_records WHERE record_id = ?",
                (record_id,),
            ).fetchone()
            return self._row_to_dict(inserted, created=True)

    def recalculate_record(
        self,
        user_id: str,
        record_id: str,
        target_factor_version: str,
        idempotency_key: str,
    ) -> Dict[str, Any]:
        """Explicitly recalculate a record under a target factor version without mutating the original."""
        uid = _require_nonempty_str(user_id, "user_id")
        orig_id = _require_nonempty_str(record_id, "record_id")
        target_ver = _require_nonempty_str(target_factor_version, "target_factor_version")
        idem_key = _require_nonempty_str(idempotency_key, "idempotency_key")

        with self._lock:
            orig = self._conn.execute(
                """
                SELECT * FROM personal_carbon_records
                WHERE user_id = ? AND record_id = ?
                """,
                (uid, orig_id),
            ).fetchone()
            if orig is None:
                raise KeyError(f"Record '{orig_id}' not found for user '{uid}'")
            if orig["withdrawn_at"] is not None:
                raise ValueError(f"Cannot recalculate withdrawn record '{orig_id}'")

            kwh_for_receipt = (
                orig["charging_energy_kwh"]
                if (orig["channel"] in EV_COMMUTE_CHANNELS and orig["charging_energy_kwh"] is not None and orig["unit"].lower() != "kwh")
                else orig["quantity"]
            )
            receipt = build_factor_receipt(
                bill_id=f"{uid}:{orig['household_id']}:{orig['period_key'] or 'unspecified'}:{orig['channel']}:{orig_id}",
                kwh=kwh_for_receipt,
                pinned_version=target_ver,
                region=orig["region"],
                boundary=orig["boundary"],
                supersedes_receipt_id=orig_id,
                idempotency_key=idem_key,
            )

            orig_meta = json.loads(orig["metadata_json"] or "{}")
            recalc_meta = {
                **orig_meta,
                "recalculation_of": orig_id,
                "previous_factor_version": orig["factor_version"],
                "previous_emission_kg": orig["emission_kg"],
                "delta_kg": round(receipt.emission_kg - orig["emission_kg"], 8),
            }
            payload_digest = _canonical_digest(
                {
                    "record_kind": "recalculation",
                    "supersedes": orig_id,
                    "target_factor_version": receipt.factor_version,
                    "quantity": orig["quantity"],
                    "region": receipt.region,
                    "boundary": receipt.boundary,
                    "emission_kg": receipt.emission_kg,
                }
            )

            existing = self._conn.execute(
                """
                SELECT * FROM personal_carbon_records
                WHERE user_id = ? AND idempotency_key = ?
                """,
                (uid, idem_key),
            ).fetchone()
            if existing is not None:
                if existing["payload_digest"] != payload_digest:
                    raise IdempotencyConflictError(
                        f"Idempotency key '{idem_key}' for user '{uid}' conflicts with existing record"
                    )
                res = self._row_to_dict(existing, created=False)
                res["delta_kg"] = round(existing["emission_kg"] - orig["emission_kg"], 8)
                return res

            new_record_id = f"pcr-{uuid.uuid4().hex[:16]}"
            recorded_at = _utc_now_iso()
            with self._conn:
                self._conn.execute(
                    """
                    INSERT INTO personal_carbon_records (
                        record_id, user_id, idempotency_key, payload_digest,
                        household_id, activity_type, channel,
                        period_start, period_end, period_key, timezone,
                        evidence_type, evidence_tier, record_kind, supersedes,
                        included_in_master_meter, charging_energy_kwh, linked_charging_ref,
                        quantity, unit, region, reference_year, boundary, gas,
                        factor_id, factor_version, factor_value,
                        source, source_doc, source_url, version_history_note,
                        emission_kg, receipt_digest, metadata_json, recorded_at
                    ) VALUES (
                        ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, 'recalculation', ?,
                        ?, ?, ?,
                        ?, ?, ?, ?, ?, ?,
                        ?, ?, ?,
                        ?, ?, ?, ?,
                        ?, ?, ?, ?
                    )
                    """,
                    (
                        new_record_id, uid, idem_key, payload_digest,
                        orig["household_id"], orig["activity_type"], orig["channel"],
                        orig["period_start"], orig["period_end"], orig["period_key"], orig["timezone"],
                        orig["evidence_type"], orig["evidence_tier"], orig_id,
                        orig["included_in_master_meter"], orig["charging_energy_kwh"], orig["linked_charging_ref"],
                        orig["quantity"], orig["unit"], receipt.region, receipt.reference_year,
                        receipt.boundary, receipt.gas,
                        receipt.factor_id, receipt.factor_version, receipt.factor_value,
                        receipt.source, receipt.source_doc, receipt.source_url, receipt.version_history_note,
                        receipt.emission_kg, receipt.digest,
                        json.dumps(recalc_meta, ensure_ascii=False, sort_keys=True),
                        recorded_at,
                    ),
                )
            inserted = self._conn.execute(
                "SELECT * FROM personal_carbon_records WHERE record_id = ?",
                (new_record_id,),
            ).fetchone()
            res = self._row_to_dict(inserted, created=True)
            res["delta_kg"] = round(receipt.emission_kg - orig["emission_kg"], 8)
            return res

    def withdraw_record(self, user_id: str, record_id: str, reason: str) -> Dict[str, Any]:
        """Soft-withdraw a record so it is excluded from active totals while keeping audit trail."""
        uid = _require_nonempty_str(user_id, "user_id")
        rec_id = _require_nonempty_str(record_id, "record_id")
        reason_clean = _require_nonempty_str(reason, "reason")

        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM personal_carbon_records
                WHERE user_id = ? AND record_id = ?
                """,
                (uid, rec_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"Record '{rec_id}' not found for user '{uid}'")
            if row["withdrawn_at"] is None:
                withdrawn_at = _utc_now_iso()
                with self._conn:
                    self._conn.execute(
                        """
                        UPDATE personal_carbon_records
                        SET withdrawn_at = ?, withdraw_reason = ?
                        WHERE user_id = ? AND record_id = ?
                        """,
                        (withdrawn_at, reason_clean, uid, rec_id),
                    )
            updated = self._conn.execute(
                "SELECT * FROM personal_carbon_records WHERE user_id = ? AND record_id = ?",
                (uid, rec_id),
            ).fetchone()
            return self._row_to_dict(updated)

    def get_record(self, user_id: str, record_id: str) -> Optional[Dict[str, Any]]:
        uid = _require_nonempty_str(user_id, "user_id")
        rec_id = _require_nonempty_str(record_id, "record_id")
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM personal_carbon_records
                WHERE user_id = ? AND record_id = ?
                """,
                (uid, rec_id),
            ).fetchone()
            return self._row_to_dict(row) if row is not None else None

    def list_records(
        self,
        user_id: str,
        *,
        include_withdrawn: bool = False,
        include_superseded: bool = False,
        period_key: Optional[str] = None,
        household_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        uid = _require_nonempty_str(user_id, "user_id")
        query = "SELECT * FROM personal_carbon_records WHERE user_id = ?"
        params: List[Any] = [uid]
        if period_key is not None:
            query += " AND period_key = ?"
            params.append(period_key)
        if household_id is not None:
            query += " AND household_id = ?"
            params.append(household_id)
        query += " ORDER BY recorded_at ASC, rowid ASC"

        with self._lock:
            rows = self._conn.execute(query, params).fetchall()

        all_recs = [self._row_to_dict(r) for r in rows]
        superseded_ids = {
            r["supersedes"]
            for r in all_recs
            if r["withdrawn_at"] is None and r["supersedes"] is not None
        }
        result: List[Dict[str, Any]] = []
        for rec in all_recs:
            if not include_withdrawn and rec["withdrawn_at"] is not None:
                continue
            if not include_superseded and rec["record_id"] in superseded_ids:
                continue
            result.append(rec)
        return result

    def _reconcile_bucket(
        self,
        household_id: str,
        period_key: Optional[str],
        records: Sequence[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Reconcile multi-source verified records within one (user_id, household_id, period_key)."""
        master_recs = [r for r in records if r["channel"] in MASTER_METER_CHANNELS]
        sub_daily_recs = [r for r in records if r["channel"] in SUB_DAILY_CHANNELS]
        ev_charger_recs = [r for r in records if r["channel"] in EV_HOME_CHARGER_CHANNELS]
        ev_commute_recs = [r for r in records if r["channel"] in EV_COMMUTE_CHANNELS]
        other_recs = [
            r
            for r in records
            if r["channel"]
            not in (
                MASTER_METER_CHANNELS
                | SUB_DAILY_CHANNELS
                | EV_HOME_CHARGER_CHANNELS
                | EV_COMMUTE_CHANNELS
            )
        ]

        master_kwh = round(sum(r["quantity"] for r in master_recs), 6) if master_recs else None
        sub_daily_kwh = round(sum(r["quantity"] for r in sub_daily_recs), 6) if sub_daily_recs else None
        ev_included_recs = [r for r in ev_charger_recs if r["included_in_master_meter"]]
        ev_separate_recs = [r for r in ev_charger_recs if not r["included_in_master_meter"]]
        ev_included_kwh = round(sum(r["quantity"] for r in ev_included_recs), 6) if ev_included_recs else 0.0
        ev_separate_kwh = round(sum(r["quantity"] for r in ev_separate_recs), 6) if ev_separate_recs else 0.0
        ev_total_charger_kwh = round(ev_included_kwh + ev_separate_kwh, 6)

        reconciliation_status = "reconciled"
        discrepancy_kwh = 0.0
        reasons: List[str] = []
        deduplicated_record_ids: List[str] = []
        counted_records: List[Dict[str, Any]] = []
        double_counting_flags: List[Dict[str, Any]] = []

        # 1. Master meter vs sub-daily readings
        base_household_kwh: Optional[float] = 0.0
        if master_recs and sub_daily_recs:
            assert master_kwh is not None and sub_daily_kwh is not None
            diff = round(abs(master_kwh - sub_daily_kwh), 6)
            if diff > _RECONCILIATION_TOL_KWH:
                reconciliation_status = "needs_reconciliation"
                discrepancy_kwh = diff
                base_household_kwh = None
                reasons.append("sub_daily_master_meter_mismatch")
            else:
                base_household_kwh = master_kwh
                counted_records.extend(master_recs)
                deduplicated_record_ids.extend(r["record_id"] for r in sub_daily_recs)
                reasons.append("sub_daily_deduplicated_against_master_meter")
        elif master_recs:
            assert master_kwh is not None
            base_household_kwh = master_kwh
            counted_records.extend(master_recs)
        elif sub_daily_recs:
            assert sub_daily_kwh is not None
            base_household_kwh = sub_daily_kwh
            counted_records.extend(sub_daily_recs)

        # 2. Home EV charger included_in_master_meter guard
        if ev_included_recs:
            if master_recs or sub_daily_recs:
                ref_total = master_kwh if master_kwh is not None else sub_daily_kwh
                if ref_total is not None and ev_included_kwh > ref_total + _RECONCILIATION_TOL_KWH:
                    reconciliation_status = "needs_reconciliation"
                    discrepancy_kwh = round(max(discrepancy_kwh, ev_included_kwh - ref_total), 6)
                    base_household_kwh = None
                    reasons.append("ev_home_charger_exceeds_master_meter")
                else:
                    deduplicated_record_ids.extend(r["record_id"] for r in ev_included_recs)
                    reasons.append("ev_home_charger_included_in_master_meter")
                    double_counting_flags.append(
                        {
                            "type": "ev_home_charger_in_master_meter",
                            "deduplicated_record_ids": [r["record_id"] for r in ev_included_recs],
                            "excluded_kwh": ev_included_kwh,
                            "action": "excluded_from_household_total",
                        }
                    )
            else:
                # No master meter or sub-daily recorded yet; count EV charger directly.
                if base_household_kwh is not None:
                    base_household_kwh = round(base_household_kwh + ev_included_kwh, 6)
                counted_records.extend(ev_included_recs)

        if ev_separate_recs:
            if base_household_kwh is not None:
                base_household_kwh = round(base_household_kwh + ev_separate_kwh, 6)
            counted_records.extend(ev_separate_recs)

        # 3. EV home charging vs EV commuting trip double-counting guard
        ev_commute_kwh = 0.0
        charger_refs = {
            r["linked_charging_ref"] for r in ev_charger_recs if r["linked_charging_ref"]
        } | {r["record_id"] for r in ev_charger_recs}
        for trip in ev_commute_recs:
            trip_kwh = (
                trip["charging_energy_kwh"]
                if trip["charging_energy_kwh"] is not None
                else (trip["quantity"] if trip["unit"].lower() == "kwh" else 0.0)
            )
            ev_commute_kwh = round(ev_commute_kwh + trip_kwh, 6)
            linked_match = bool(trip["linked_charging_ref"] and trip["linked_charging_ref"] in charger_refs)
            same_period_overlap = bool(
                period_key is not None and (ev_charger_recs or master_recs) and trip_kwh > 0
            )
            if linked_match or same_period_overlap:
                deduplicated_record_ids.append(trip["record_id"])
                reasons.append("ev_commute_charging_deduplicated_against_home_charging")
                double_counting_flags.append(
                    {
                        "type": "ev_home_charging_commute_overlap",
                        "ev_commute_record_id": trip["record_id"],
                        "ev_charger_record_ids": [r["record_id"] for r in ev_charger_recs],
                        "overlapping_kwh": trip_kwh,
                        "linked_charging_ref": trip["linked_charging_ref"],
                        "action": "deduplicated_ev_commute_charging",
                    }
                )
            else:
                counted_records.append(trip)
                if base_household_kwh is not None and trip["unit"].lower() == "kwh":
                    base_household_kwh = round(base_household_kwh + trip_kwh, 6)

        # 4. Any other verified channels
        for rec in other_recs:
            counted_records.append(rec)
            if base_household_kwh is not None and rec["unit"].lower() == "kwh":
                base_household_kwh = round(base_household_kwh + rec["quantity"], 6)

        # If bucket needs reconciliation, do not sum conflicting sources into emissions.
        counted_co2_kg = 0.0
        counted_lifecycle_co2e_kg = 0.0
        if reconciliation_status == "reconciled":
            for rec in counted_records:
                if rec["gas"] == "CO2e":
                    counted_lifecycle_co2e_kg = round(counted_lifecycle_co2e_kg + rec["emission_kg"], 8)
                else:
                    counted_co2_kg = round(counted_co2_kg + rec["emission_kg"], 8)

        # Compute non-double-counted household-remainder vs EV attribution breakdown.
        ev_attributed_kwh = ev_total_charger_kwh if ev_total_charger_kwh > 0 else ev_commute_kwh
        household_remainder_kwh: Optional[float] = None
        household_remainder_co2_kg: Optional[float] = None
        ev_attributed_co2_kg: Optional[float] = None
        if (
            reconciliation_status == "reconciled"
            and base_household_kwh is not None
            and base_household_kwh > 0
        ):
            bounded_ev_kwh = min(ev_attributed_kwh, base_household_kwh)
            household_remainder_kwh = round(base_household_kwh - bounded_ev_kwh, 6)
            total_bucket_emission = counted_co2_kg if counted_co2_kg > 0 else counted_lifecycle_co2e_kg
            effective_factor = total_bucket_emission / base_household_kwh
            ev_attributed_co2_kg = round(bounded_ev_kwh * effective_factor, 8)
            household_remainder_co2_kg = round(total_bucket_emission - ev_attributed_co2_kg, 8)

        return {
            "household_id": household_id,
            "period_key": period_key,
            "master_meter_kwh": master_kwh,
            "sub_daily_kwh": sub_daily_kwh,
            "ev_home_charger_kwh": ev_total_charger_kwh,
            "ev_commute_kwh": ev_commute_kwh,
            "reconciled_electricity_kwh": base_household_kwh,
            "reconciliation_status": reconciliation_status,
            "discrepancy_kwh": discrepancy_kwh,
            "verified_co2_kg": counted_co2_kg,
            "verified_lifecycle_co2e_kg": counted_lifecycle_co2e_kg,
            "breakdown": {
                "household_remainder_kwh": household_remainder_kwh,
                "household_remainder_co2_kg": household_remainder_co2_kg,
                "ev_kwh": round(ev_attributed_kwh, 6) if reconciliation_status == "reconciled" else None,
                "ev_co2_kg": ev_attributed_co2_kg,
            },
            "deduplicated_record_ids": deduplicated_record_ids,
            "counted_record_ids": [r["record_id"] for r in counted_records] if reconciliation_status == "reconciled" else [],
            "double_counting_flags": double_counting_flags,
            "reasons": reasons,
        }

    def get_account_summary(
        self,
        user_id: str,
        *,
        period_key: Optional[str] = None,
        household_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Compute strictly user-isolated account summary separating verified vs self-reported emissions."""
        uid = _require_nonempty_str(user_id, "user_id")
        all_recs = self.list_records(
            uid,
            include_withdrawn=True,
            include_superseded=True,
            period_key=period_key,
            household_id=household_id,
        )
        withdrawn_count = sum(1 for r in all_recs if r["withdrawn_at"] is not None)
        non_withdrawn = [r for r in all_recs if r["withdrawn_at"] is None]
        superseded_ids = {
            r["supersedes"] for r in non_withdrawn if r["supersedes"] is not None
        }
        active_recs = [r for r in non_withdrawn if r["record_id"] not in superseded_ids]
        superseded_count = len(non_withdrawn) - len(active_recs)

        verified_active = [r for r in active_recs if r["evidence_tier"] == "verified"]
        self_reported_active = [r for r in active_recs if r["evidence_tier"] == "self_reported"]

        # Group verified records by (household_id, period_key). Unknown period_key records are kept
        # separate per record_id so unknown dates are never fabricated or merged.
        buckets: Dict[Tuple[str, Optional[str], Optional[str]], List[Dict[str, Any]]] = {}
        for rec in verified_active:
            if rec["period_key"] is None:
                key = (rec["household_id"], None, rec["record_id"])
            else:
                key = (rec["household_id"], rec["period_key"], None)
            buckets.setdefault(key, []).append(rec)

        periods_out: Dict[str, Dict[str, Any]] = {}
        overall_status = "no_records" if not verified_active else "reconciled"
        total_discrepancy_kwh = 0.0
        total_reconciled_kwh: Optional[float] = 0.0 if verified_active else 0.0
        verified_co2_kg = 0.0
        verified_lifecycle_co2e_kg = 0.0
        all_double_counting_flags: List[Dict[str, Any]] = []
        total_hh_rem_kwh: Optional[float] = 0.0
        total_hh_rem_co2: Optional[float] = 0.0
        total_ev_kwh: Optional[float] = 0.0
        total_ev_co2: Optional[float] = 0.0

        for (hh_id, p_key, solo_id), bucket_recs in buckets.items():
            bucket_res = self._reconcile_bucket(hh_id, p_key, bucket_recs)
            label_key = f"{hh_id}|{p_key}" if p_key is not None else f"{hh_id}|unspecified|{solo_id}"
            periods_out[label_key] = bucket_res
            all_double_counting_flags.extend(bucket_res["double_counting_flags"])
            total_discrepancy_kwh = round(total_discrepancy_kwh + bucket_res["discrepancy_kwh"], 6)
            if bucket_res["reconciliation_status"] == "needs_reconciliation":
                overall_status = "needs_reconciliation"
                total_reconciled_kwh = None
                total_hh_rem_kwh = None
                total_hh_rem_co2 = None
                total_ev_kwh = None
                total_ev_co2 = None
            elif total_reconciled_kwh is not None and bucket_res["reconciled_electricity_kwh"] is not None:
                total_reconciled_kwh = round(
                    total_reconciled_kwh + bucket_res["reconciled_electricity_kwh"], 6
                )
                bd = bucket_res["breakdown"]
                if total_hh_rem_kwh is not None and bd["household_remainder_kwh"] is not None:
                    total_hh_rem_kwh = round(total_hh_rem_kwh + bd["household_remainder_kwh"], 6)
                if total_hh_rem_co2 is not None and bd["household_remainder_co2_kg"] is not None:
                    total_hh_rem_co2 = round(total_hh_rem_co2 + bd["household_remainder_co2_kg"], 8)
                if total_ev_kwh is not None and bd["ev_kwh"] is not None:
                    total_ev_kwh = round(total_ev_kwh + bd["ev_kwh"], 6)
                if total_ev_co2 is not None and bd["ev_co2_kg"] is not None:
                    total_ev_co2 = round(total_ev_co2 + bd["ev_co2_kg"], 8)
            verified_co2_kg = round(verified_co2_kg + bucket_res["verified_co2_kg"], 8)
            verified_lifecycle_co2e_kg = round(
                verified_lifecycle_co2e_kg + bucket_res["verified_lifecycle_co2e_kg"], 8
            )

        # Strict CO2 vs CO2e boundary guard: never silently add CO2 and CO2e together.
        has_verified_co2 = any(
            r["gas"] == "CO2" for r in verified_active
        ) and verified_co2_kg > 0
        has_verified_co2e = any(
            r["gas"] == "CO2e" for r in verified_active
        ) and verified_lifecycle_co2e_kg > 0
        mixed_gas_boundaries = has_verified_co2 and has_verified_co2e
        if mixed_gas_boundaries:
            verified_total: Optional[float] = None
        elif has_verified_co2e:
            verified_total = verified_lifecycle_co2e_kg
        else:
            verified_total = verified_co2_kg

        # Self-reported emissions are strictly physically separated from verified_co2e_kg.
        self_reported_co2e_kg = round(
            sum(r["emission_kg"] for r in self_reported_active), 8
        )

        factor_versions_used = sorted(
            {r["factor_version"] for r in active_recs if r["factor_version"]}
        )

        return {
            "user_id": uid,
            "verified_co2e_kg": verified_total,
            "verified_co2_kg": verified_co2_kg,
            "verified_lifecycle_co2e_kg": verified_lifecycle_co2e_kg,
            "mixed_gas_boundaries": mixed_gas_boundaries,
            "self_reported_co2e_kg": self_reported_co2e_kg,
            "reconciled_electricity_kwh": total_reconciled_kwh,
            "reconciliation_status": overall_status,
            "discrepancy_kwh": total_discrepancy_kwh,
            "breakdown": {
                "household_remainder_kwh": total_hh_rem_kwh,
                "household_remainder_co2_kg": total_hh_rem_co2,
                "ev_kwh": total_ev_kwh,
                "ev_co2_kg": total_ev_co2,
            },
            "periods": periods_out,
            "double_counting_flags": all_double_counting_flags,
            "active_record_count": len(active_recs),
            "verified_record_count": len(verified_active),
            "self_reported_record_count": len(self_reported_active),
            "withdrawn_record_count": withdrawn_count,
            "superseded_record_count": superseded_count,
            "factor_versions_used": factor_versions_used,
        }
