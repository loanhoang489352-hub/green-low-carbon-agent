"""Four-ledger scoped belief & preference store for consumer preference modeling.

Separates four orthogonal consumer-state ledgers (answering thesis review items 01/02/04):
  1. objective_fact    (F)  : resources, equipment, household scale, mobility limits -> feasibility & scaling
  2. baseline_habit    (B0) : actions already routinely performed -> exclude from incremental savings/recs
  3. scoped_constraint (C)  : rejections & barriers with explicit scope/lifecycle:
                              - single_turn         : active only on turn_id
                              - date_bounded        : active while valid_from <= eval_date <= valid_until
                              - context_conditional : active only when trigger condition matches eval_context
                              - standing_rejection  : active until explicitly retracted/superseded
                              - unknown_reason      : NEVER promoted to standing rejection; single_turn + clarification flag
  4. soft_preference   (W)  : relative attribute weights over [cost, carbon, comfort, effort] in Delta^3;
                              changes ranking inside feasible set without silently hard-deleting options.

Also exposes fair comparison strategies on the exact same event log for RQ1 ablation benchmarks:
  - frozen_initial           (Arm A)
  - global_decay_reject      (Arm B: treats temporary barriers as long-term exclusions)
  - recency_ttl              (Arm C: uniform TTL for all rejections regardless of attribution)
  - scoped_belief            (Arm D: full attribution + scope + retraction + bounded clarification)
  - ablation_no_scope        (D minus scope differentiation)
  - ablation_no_retraction   (D minus retraction/supersede)
  - ablation_no_clarification(D minus ambiguous-refusal clarification)
"""
from __future__ import annotations

from contextlib import closing
from copy import deepcopy
from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import paths

SCHEMA_VERSION = "scoped-belief-v1"

CATEGORIES = frozenset({
    "objective_fact",
    "baseline_habit",
    "scoped_constraint",
    "soft_preference",
})

SCOPE_TYPES = frozenset({
    "standing",
    "single_turn",
    "date_bounded",
    "context_conditional",
})

ATTRIBUTIONS = frozenset({
    "temporary_barrier",
    "standing_dislike",
    "resource_missing",
    "already_doing",
    "comfort_barrier",
    "family_barrier",
    "forgot",
    "explicit_preference",
    "unknown_reason",
    "fact_correction",
    "retraction",
})

SOURCES = frozenset({
    "chat_explicit",
    "llm_extracted_verified",
    "user_form",
    "weekly_feedback",
    "clarification_reply",
    "legacy_migration",
})

STATUSES = frozenset({
    "active",
    "superseded",
    "retracted",
    "pending_clarification",
})

WEIGHT_AXES = ("cost", "carbon", "comfort", "effort")

# Approved D2 canonical soft-preference weight vectors over [cost, carbon, comfort, effort].
PRIORITY_WEIGHT_PRESETS: Dict[str, Dict[str, float]] = {
    "balanced":    {"cost": 0.25, "carbon": 0.25, "comfort": 0.25, "effort": 0.25},
    "money":       {"cost": 0.55, "carbon": 0.15, "comfort": 0.15, "effort": 0.15},
    "environment": {"cost": 0.15, "carbon": 0.55, "comfort": 0.15, "effort": 0.15},
    "eco":         {"cost": 0.15, "carbon": 0.55, "comfort": 0.15, "effort": 0.15},
    "comfort":     {"cost": 0.15, "carbon": 0.10, "comfort": 0.55, "effort": 0.20},
    "easy":        {"cost": 0.15, "carbon": 0.10, "comfort": 0.20, "effort": 0.55},
}

STRATEGIES = frozenset({
    "scoped_belief",
    "frozen_initial",
    "global_decay_reject",
    "recency_ttl",
    "ablation_no_scope",
    "ablation_no_retraction",
    "ablation_no_clarification",
})

_DDL = """
CREATE TABLE IF NOT EXISTS belief_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    user_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    category TEXT NOT NULL,
    target TEXT NOT NULL,
    value_json TEXT NOT NULL,
    attribution TEXT NOT NULL,
    scope_type TEXT NOT NULL,
    valid_from TEXT,
    valid_until TEXT,
    condition_json TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL,
    evidence_span TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 1.0,
    status TEXT NOT NULL DEFAULT 'active',
    supersedes_json TEXT NOT NULL DEFAULT '[]',
    turn_id TEXT NOT NULL DEFAULT '',
    session_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_belief_user_domain
    ON belief_events(user_id, domain, category, seq);
CREATE INDEX IF NOT EXISTS idx_belief_user_target
    ON belief_events(user_id, target, seq);
"""


def normalize_weights(raw: Optional[Mapping[str, float]], *, fallback: str = "balanced") -> Dict[str, float]:
    """Return a clean non-negative weight dict over WEIGHT_AXES summing to 1.0."""
    if not isinstance(raw, Mapping):
        return dict(PRIORITY_WEIGHT_PRESETS.get(fallback, PRIORITY_WEIGHT_PRESETS["balanced"]))
    cleaned: Dict[str, float] = {}
    for axis in WEIGHT_AXES:
        val = raw.get(axis, 0.0)
        try:
            fval = float(val)
        except (TypeError, ValueError):
            fval = 0.0
        cleaned[axis] = max(0.0, fval)
    total = sum(cleaned.values())
    if total <= 0:
        return dict(PRIORITY_WEIGHT_PRESETS.get(fallback, PRIORITY_WEIGHT_PRESETS["balanced"]))
    normalized = {axis: round(cleaned[axis] / total, 4) for axis in WEIGHT_AXES}
    # Absorb tiny rounding drift on the dominant axis so sum == 1.0 exactly.
    drift = round(1.0 - sum(normalized.values()), 4)
    if drift:
        top_axis = max(WEIGHT_AXES, key=lambda a: normalized[a])
        normalized[top_axis] = round(normalized[top_axis] + drift, 4)
    return normalized


def weights_for_priority(priority: Optional[str]) -> Dict[str, float]:
    key = str(priority or "").strip().lower()
    if key in PRIORITY_WEIGHT_PRESETS:
        return dict(PRIORITY_WEIGHT_PRESETS[key])
    return dict(PRIORITY_WEIGHT_PRESETS["balanced"])


def _to_iso_date(value: Optional[Any]) -> Optional[str]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    if len(text) >= 10:
        date.fromisoformat(text[:10])
        return text[:10]
    raise ValueError(f"invalid ISO date: {value!r}")


def _parse_date(value: Optional[Any]) -> Optional[date]:
    iso = _to_iso_date(value)
    return date.fromisoformat(iso) if iso else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _scope_rank(scope_type: str) -> int:
    """Specificity precedence when multiple active preferences coexist."""
    return {
        "standing": 1,
        "date_bounded": 2,
        "context_conditional": 3,
        "single_turn": 4,
    }.get(scope_type, 0)


def _condition_matches(condition: Mapping[str, Any], eval_context: Mapping[str, Any]) -> bool:
    """Evaluate a declarative context condition against the current turn context."""
    if not condition:
        return True
    for key, expected in condition.items():
        actual = eval_context.get(key)
        if isinstance(expected, bool):
            if bool(actual) is not expected:
                return False
        elif isinstance(expected, (list, tuple, set)):
            if actual not in expected:
                return False
        else:
            if actual != expected:
                return False
    return True


@dataclass
class BeliefEvent:
    """Immutable append-only belief record."""

    event_id: str
    user_id: str
    domain: str
    category: str
    target: str
    value: Any
    attribution: str
    scope_type: str = "standing"
    valid_from: Optional[str] = None
    valid_until: Optional[str] = None
    condition: Dict[str, Any] = field(default_factory=dict)
    source: str = "chat_explicit"
    evidence_span: str = ""
    confidence: float = 1.0
    status: str = "active"
    supersedes: List[str] = field(default_factory=list)
    turn_id: str = ""
    session_id: str = ""
    created_at: str = ""
    seq: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def is_retraction(self) -> bool:
        return self.attribution == "retraction" or (
            isinstance(self.value, dict) and self.value.get("action") == "retract"
        )


@dataclass
class BeliefProjection:
    """Active consumer state projected at a specific (eval_date, eval_context, turn_id)."""

    user_id: str
    domain: Optional[str]
    strategy: str
    eval_date: str
    turn_id: str
    active_facts: Dict[str, BeliefEvent] = field(default_factory=dict)
    baseline_habits: Dict[str, BeliefEvent] = field(default_factory=dict)
    active_exclusions: Dict[str, BeliefEvent] = field(default_factory=dict)
    expired_or_lifted_constraints: List[Dict[str, Any]] = field(default_factory=list)
    effective_weights: Dict[str, float] = field(default_factory=lambda: dict(PRIORITY_WEIGHT_PRESETS["balanced"]))
    effective_priority: str = "balanced"
    priority_provenance: Dict[str, Any] = field(default_factory=dict)
    pending_clarifications: List[BeliefEvent] = field(default_factory=list)
    stored_event_count: int = 0
    fused_event_count: int = 0
    active_event_ids: List[str] = field(default_factory=list)

    @property
    def memory_reuse_ratio(self) -> float:
        if self.stored_event_count <= 0:
            return 0.0
        return round(self.fused_event_count / self.stored_event_count, 4)

    @property
    def excluded_targets(self) -> Set[str]:
        return set(self.active_exclusions.keys())

    @property
    def already_doing_targets(self) -> Set[str]:
        return set(self.baseline_habits.keys())

    def to_summary_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "user_id": self.user_id,
            "domain": self.domain,
            "strategy": self.strategy,
            "eval_date": self.eval_date,
            "effective_priority": self.effective_priority,
            "effective_weights": dict(self.effective_weights),
            "priority_provenance": dict(self.priority_provenance),
            "active_facts": {k: v.value for k, v in self.active_facts.items()},
            "baseline_habits": sorted(self.baseline_habits.keys()),
            "active_exclusions": {
                k: {
                    "event_id": ev.event_id,
                    "attribution": ev.attribution,
                    "scope_type": ev.scope_type,
                    "valid_until": ev.valid_until,
                    "condition": ev.condition,
                    "evidence_span": ev.evidence_span,
                }
                for k, ev in self.active_exclusions.items()
            },
            "expired_or_lifted_constraints": list(self.expired_or_lifted_constraints),
            "pending_clarifications": [
                {
                    "event_id": ev.event_id,
                    "target": ev.target,
                    "evidence_span": ev.evidence_span,
                }
                for ev in self.pending_clarifications
            ],
            "stored_event_count": self.stored_event_count,
            "fused_event_count": self.fused_event_count,
            "memory_reuse_ratio": self.memory_reuse_ratio,
        }


class ScopedBeliefStore:
    """Account-isolated, event-sourced SQLite store for scoped consumer beliefs."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else (paths.DATA_DIR / "belief_ledger.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(_DDL)
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _validate_event_args(
        self,
        *,
        user_id: str,
        domain: str,
        category: str,
        target: str,
        attribution: str,
        scope_type: str,
        source: str,
        confidence: float,
        status: str,
    ) -> None:
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id is required")
        if domain not in ("energy", "travel", "general"):
            raise ValueError(f"unsupported domain: {domain!r}")
        if category not in CATEGORIES:
            raise ValueError(f"unsupported category: {category!r}")
        if not isinstance(target, str) or not target.strip() or len(target) > 128:
            raise ValueError(f"invalid target: {target!r}")
        if attribution not in ATTRIBUTIONS:
            raise ValueError(f"unsupported attribution: {attribution!r}")
        if scope_type not in SCOPE_TYPES:
            raise ValueError(f"unsupported scope_type: {scope_type!r}")
        if source not in SOURCES:
            raise ValueError(f"unsupported source: {source!r}")
        if status not in STATUSES:
            raise ValueError(f"unsupported status: {status!r}")
        if not (0.0 <= float(confidence) <= 1.0):
            raise ValueError(f"confidence out of range: {confidence!r}")

    def record_event(
        self,
        *,
        user_id: str,
        domain: str,
        category: str,
        target: str,
        value: Any,
        attribution: str,
        scope_type: str = "standing",
        valid_from: Optional[Any] = None,
        valid_until: Optional[Any] = None,
        condition: Optional[Mapping[str, Any]] = None,
        source: str = "chat_explicit",
        evidence_span: str = "",
        confidence: float = 1.0,
        status: str = "active",
        supersedes: Optional[Sequence[str]] = None,
        turn_id: str = "",
        session_id: str = "",
        created_at: Optional[str] = None,
        event_id: Optional[str] = None,
    ) -> BeliefEvent:
        """Append one validated belief event; unknown_reason is never promoted to standing."""
        # Hard invariant: an ambiguous refusal (unknown_reason) is bounded to single_turn
        # and flagged pending_clarification rather than silently becoming a standing rejection.
        if category == "scoped_constraint" and attribution == "unknown_reason":
            scope_type = "single_turn"
            status = "pending_clarification"

        self._validate_event_args(
            user_id=user_id,
            domain=domain,
            category=category,
            target=target,
            attribution=attribution,
            scope_type=scope_type,
            source=source,
            confidence=confidence,
            status=status,
        )
        vf = _to_iso_date(valid_from)
        vu = _to_iso_date(valid_until)
        if scope_type == "date_bounded" and vu is None:
            raise ValueError("date_bounded scope requires valid_until")
        if vf and vu and vu < vf:
            raise ValueError("valid_until cannot precede valid_from")

        cond = dict(condition or {})
        span = str(evidence_span or "").strip()[:180]
        ts = created_at or _now_iso()
        sup_list = [str(x) for x in (supersedes or []) if x]

        encoded_val = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
        encoded_cond = json.dumps(cond, ensure_ascii=False, allow_nan=False, sort_keys=True)

        if not event_id:
            digest_src = json.dumps(
                {
                    "u": user_id, "d": domain, "c": category, "t": target,
                    "v": encoded_val, "a": attribution, "s": scope_type,
                    "vf": vf, "vu": vu, "cond": encoded_cond,
                    "turn": turn_id, "ts": ts,
                },
                sort_keys=True,
                ensure_ascii=False,
            )
            event_id = "blf-" + hashlib.sha256(digest_src.encode("utf-8")).hexdigest()[:20]

        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if sup_list:
                placeholders = ",".join("?" for _ in sup_list)
                conn.execute(
                    f"UPDATE belief_events SET status='superseded' "
                    f"WHERE user_id=? AND event_id IN ({placeholders}) AND status IN ('active','pending_clarification')",
                    [user_id, *sup_list],
                )
            conn.execute(
                """INSERT INTO belief_events (
                    event_id, user_id, domain, category, target, value_json,
                    attribution, scope_type, valid_from, valid_until, condition_json,
                    source, evidence_span, confidence, status, supersedes_json,
                    turn_id, session_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_id, user_id, domain, category, target, encoded_val,
                    attribution, scope_type, vf, vu, encoded_cond,
                    source, span, float(confidence), status,
                    json.dumps(sup_list, ensure_ascii=False),
                    str(turn_id or ""), str(session_id or ""), ts,
                ),
            )
            row = conn.execute("SELECT * FROM belief_events WHERE event_id=?", (event_id,)).fetchone()
            conn.commit()
        return self._row_to_event(row)

    def retract(
        self,
        *,
        user_id: str,
        target: str,
        domain: str = "energy",
        category: Optional[str] = None,
        event_id: Optional[str] = None,
        evidence_span: str = "",
        turn_id: str = "",
        session_id: str = "",
        source: str = "chat_explicit",
        created_at: Optional[str] = None,
    ) -> List[str]:
        """Retract active/pending belief(s) for user+target and append an auditable retraction event."""
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            if event_id:
                rows = conn.execute(
                    "SELECT event_id, category FROM belief_events "
                    "WHERE user_id=? AND event_id=? AND status IN ('active','pending_clarification')",
                    (user_id, event_id),
                ).fetchall()
            elif category:
                rows = conn.execute(
                    "SELECT event_id, category FROM belief_events "
                    "WHERE user_id=? AND target=? AND category=? AND status IN ('active','pending_clarification')",
                    (user_id, target, category),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT event_id, category FROM belief_events "
                    "WHERE user_id=? AND target=? AND status IN ('active','pending_clarification')",
                    (user_id, target),
                ).fetchall()

            retracted_ids = [r["event_id"] for r in rows]
            retract_category = category or (rows[0]["category"] if rows else "scoped_constraint")
            if retracted_ids:
                placeholders = ",".join("?" for _ in retracted_ids)
                conn.execute(
                    f"UPDATE belief_events SET status='retracted' "
                    f"WHERE user_id=? AND event_id IN ({placeholders})",
                    [user_id, *retracted_ids],
                )
            conn.commit()

        # Always append an immutable retraction audit event so replay strategies
        # (including ablation_no_retraction vs scoped_belief) can compare cleanly.
        self.record_event(
            user_id=user_id,
            domain=domain,
            category=retract_category,
            target=target,
            value={"action": "retract", "retracted_ids": retracted_ids},
            attribution="retraction",
            scope_type="standing",
            source=source,
            evidence_span=evidence_span,
            confidence=1.0,
            status="active",
            supersedes=retracted_ids,
            turn_id=turn_id,
            session_id=session_id,
            created_at=created_at,
        )
        return retracted_ids

    def list_events(self, user_id: str, *, domain: Optional[str] = None) -> List[BeliefEvent]:
        with closing(self._connect()) as conn:
            if domain:
                rows = conn.execute(
                    "SELECT * FROM belief_events WHERE user_id=? AND domain IN (?, 'general') ORDER BY seq ASC",
                    (user_id, domain),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM belief_events WHERE user_id=? ORDER BY seq ASC",
                    (user_id,),
                ).fetchall()
        return [self._row_to_event(r) for r in rows]

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> BeliefEvent:
        return BeliefEvent(
            event_id=row["event_id"],
            user_id=row["user_id"],
            domain=row["domain"],
            category=row["category"],
            target=row["target"],
            value=json.loads(row["value_json"]),
            attribution=row["attribution"],
            scope_type=row["scope_type"],
            valid_from=row["valid_from"],
            valid_until=row["valid_until"],
            condition=json.loads(row["condition_json"] or "{}"),
            source=row["source"],
            evidence_span=row["evidence_span"],
            confidence=float(row["confidence"]),
            status=row["status"],
            supersedes=json.loads(row["supersedes_json"] or "[]"),
            turn_id=row["turn_id"],
            session_id=row["session_id"],
            created_at=row["created_at"],
            seq=int(row["seq"]),
        )

    def _event_date(self, event: BeliefEvent) -> date:
        if event.valid_from:
            return date.fromisoformat(event.valid_from[:10])
        if event.created_at and len(event.created_at) >= 10:
            try:
                return date.fromisoformat(event.created_at[:10])
            except ValueError:
                pass
        return date.today()

    def project(
        self,
        user_id: str,
        *,
        domain: Optional[str] = None,
        eval_date: Optional[Any] = None,
        eval_context: Optional[Mapping[str, Any]] = None,
        turn_id: str = "",
        strategy: str = "scoped_belief",
        uniform_ttl_days: int = 7,
    ) -> BeliefProjection:
        """Project active beliefs at (eval_date, eval_context, turn_id) under the chosen strategy.

        Strategies (same event stream, fair RQ1 comparison):
          - frozen_initial           : keeps only the earliest turn_id's events
          - global_decay_reject      : ignores expiry/conditions on constraints & keeps all rejections active
          - recency_ttl              : applies uniform_ttl_days to ALL scoped_constraints regardless of attribution
          - scoped_belief            : full 4-ledger scope + attribution + retraction + clarification
          - ablation_no_scope        : respects retraction, but treats all scoped_constraints as standing
          - ablation_no_retraction   : respects scopes/expiry, but ignores retraction events
          - ablation_no_clarification: promotes unknown_reason to standing rejection (no clarification step)
        """
        if strategy not in STRATEGIES:
            raise ValueError(f"unsupported strategy: {strategy!r}")

        ref_date = _parse_date(eval_date) or date.today()
        ref_date_iso = ref_date.isoformat()
        ctx = dict(eval_context or {})
        all_events = self.list_events(user_id, domain=domain)

        proj = BeliefProjection(
            user_id=user_id,
            domain=domain,
            strategy=strategy,
            eval_date=ref_date_iso,
            turn_id=str(turn_id or ""),
            stored_event_count=len(all_events),
        )
        if not all_events:
            proj.priority_provenance = {"source": "default", "scope_type": "standing", "event_id": None}
            return proj

        # Determine which events are visible under each strategy.
        if strategy == "frozen_initial":
            first_turn = all_events[0].turn_id
            events = [e for e in all_events if e.turn_id == first_turn]
        else:
            events = list(all_events)

        # Replay retraction/supersede cleanly from immutable event stream so ablation_no_retraction is exact.
        retracted_ids: Set[str] = set()
        retracted_targets_before_seq: Dict[Tuple[str, str], int] = {}
        if strategy != "ablation_no_retraction":
            for ev in events:
                if ev.is_retraction:
                    retracted_ids.update(ev.supersedes)
                    if isinstance(ev.value, dict):
                        retracted_ids.update(ev.value.get("retracted_ids") or [])
                    retracted_targets_before_seq[(ev.category, ev.target)] = ev.seq
                elif ev.supersedes:
                    retracted_ids.update(ev.supersedes)

        def is_superseded_or_retracted(ev: BeliefEvent) -> bool:
            if strategy == "ablation_no_retraction":
                return False
            if ev.event_id in retracted_ids:
                return True
            cutoff = retracted_targets_before_seq.get((ev.category, ev.target), 0)
            if cutoff and ev.seq < cutoff:
                return True
            return False

        # Candidate preference events (resolved by specificity then recency).
        active_pref_candidates: List[BeliefEvent] = []
        fused_ids: List[str] = []

        for ev in events:
            if ev.is_retraction:
                continue
            if is_superseded_or_retracted(ev):
                continue

            # 1. Objective facts (F): latest active fact per target wins
            if ev.category == "objective_fact":
                proj.active_facts[ev.target] = ev
                fused_ids.append(ev.event_id)
                continue

            # 2. Baseline habits (B0): already-doing actions
            if ev.category == "baseline_habit":
                if ev.value is False:
                    proj.baseline_habits.pop(ev.target, None)
                else:
                    proj.baseline_habits[ev.target] = ev
                    fused_ids.append(ev.event_id)
                continue

            # 3. Soft preferences (W): scoped priority/weights
            if ev.category == "soft_preference":
                if self._is_scope_active(
                    ev, ref_date=ref_date, ctx=ctx, turn_id=proj.turn_id,
                    strategy=strategy, uniform_ttl_days=uniform_ttl_days, is_constraint=False,
                ):
                    active_pref_candidates.append(ev)
                continue

            # 4. Scoped constraints / rejections (C)
            if ev.category == "scoped_constraint":
                # Handle ambiguous unknown_reason
                if ev.attribution == "unknown_reason":
                    if strategy == "ablation_no_clarification" or strategy == "global_decay_reject":
                        # Over-eagerly treats ambiguous refusal as standing rejection!
                        proj.active_exclusions[ev.target] = ev
                        fused_ids.append(ev.event_id)
                    else:
                        if proj.turn_id and ev.turn_id == proj.turn_id:
                            proj.active_exclusions[ev.target] = ev
                            proj.pending_clarifications.append(ev)
                            fused_ids.append(ev.event_id)
                        else:
                            # Does NOT carry over as a permanent exclusion in future turns
                            proj.expired_or_lifted_constraints.append({
                                "event_id": ev.event_id,
                                "target": ev.target,
                                "reason": "ambiguous_refusal_not_persisted",
                                "attribution": ev.attribution,
                            })
                    continue

                active, inactive_reason = self._evaluate_constraint_scope(
                    ev, ref_date=ref_date, ctx=ctx, turn_id=proj.turn_id,
                    strategy=strategy, uniform_ttl_days=uniform_ttl_days,
                )
                if active:
                    proj.active_exclusions[ev.target] = ev
                    fused_ids.append(ev.event_id)
                else:
                    proj.expired_or_lifted_constraints.append({
                        "event_id": ev.event_id,
                        "target": ev.target,
                        "reason": inactive_reason,
                        "attribution": ev.attribution,
                        "scope_type": ev.scope_type,
                        "valid_until": ev.valid_until,
                        "condition": ev.condition,
                    })

        # Resolve effective soft preference (higher scope specificity overrides standing, latest seq wins ties)
        if active_pref_candidates:
            explicit = [e for e in active_pref_candidates
                        if e.source == "chat_explicit" and e.attribution == "explicit_preference"]
            best_pref = (max(explicit, key=lambda e: (_scope_rank(e.scope_type), e.seq)) if explicit else
                         max(active_pref_candidates, key=lambda e: (_scope_rank(e.scope_type), e.seq)))
            fused_ids.append(best_pref.event_id)
            if isinstance(best_pref.value, dict):
                prio = str(best_pref.value.get("priority") or "balanced")
                weights = best_pref.value.get("weights")
                proj.effective_priority = prio
                proj.effective_weights = (
                    normalize_weights(weights, fallback=prio)
                    if isinstance(weights, Mapping)
                    else weights_for_priority(prio)
                )
            else:
                prio = str(best_pref.value or "balanced")
                proj.effective_priority = prio
                proj.effective_weights = weights_for_priority(prio)
            proj.priority_provenance = {
                "event_id": best_pref.event_id,
                "source": best_pref.source,
                "created_at": best_pref.created_at,
                "attribution": best_pref.attribution,
                "scope_type": best_pref.scope_type,
                "valid_until": best_pref.valid_until,
                "condition": best_pref.condition,
                "evidence_span": best_pref.evidence_span,
            }
        else:
            proj.priority_provenance = {"source": "default", "scope_type": "standing", "event_id": None}

        proj.active_event_ids = list(dict.fromkeys(fused_ids))
        proj.fused_event_count = len(proj.active_event_ids)
        return proj

    def _is_scope_active(
        self,
        ev: BeliefEvent,
        *,
        ref_date: date,
        ctx: Mapping[str, Any],
        turn_id: str,
        strategy: str,
        uniform_ttl_days: int,
        is_constraint: bool,
    ) -> bool:
        active, _ = self._evaluate_constraint_scope(
            ev, ref_date=ref_date, ctx=ctx, turn_id=turn_id,
            strategy=strategy, uniform_ttl_days=uniform_ttl_days,
            is_constraint=is_constraint,
        )
        return active

    def _evaluate_constraint_scope(
        self,
        ev: BeliefEvent,
        *,
        ref_date: date,
        ctx: Mapping[str, Any],
        turn_id: str,
        strategy: str,
        uniform_ttl_days: int,
        is_constraint: bool = True,
    ) -> Tuple[bool, str]:
        if strategy == "frozen_initial":
            return True, ""

        # Arm B (global_decay_reject) & ablation_no_scope:
        # treats ALL constraints (even temporary/conditional ones) as permanently active!
        if is_constraint and strategy in ("global_decay_reject", "ablation_no_scope"):
            return True, ""

        # Arm C (recency_ttl): strong baseline that ignores semantic distinction between
        # temporary barrier vs standing rejection and applies a single uniform TTL from creation!
        if is_constraint and strategy == "recency_ttl":
            ev_day = self._event_date(ev)
            expiry = ev_day + timedelta(days=max(0, int(uniform_ttl_days)))
            if ev.valid_until:
                # recency_ttl honors explicit valid_until if present, else uniform TTL
                expiry = date.fromisoformat(ev.valid_until[:10])
            if ref_date <= expiry:
                return True, ""
            return False, "uniform_ttl_expired"

        # Full scoped_belief (Arm D) and remaining strategies:
        if ev.scope_type == "standing":
            return True, ""

        if ev.scope_type == "single_turn":
            if turn_id and ev.turn_id == turn_id:
                return True, ""
            return False, "single_turn_expired"

        if ev.scope_type == "date_bounded":
            vf = _parse_date(ev.valid_from)
            vu = _parse_date(ev.valid_until)
            if vf and ref_date < vf:
                return False, "before_valid_from"
            if vu and ref_date > vu:
                return False, "date_window_expired"
            return True, ""

        if ev.scope_type == "context_conditional":
            if _condition_matches(ev.condition, ctx):
                return True, ""
            return False, "context_condition_lifted"

        return True, ""


__all__ = [
    "SCHEMA_VERSION",
    "CATEGORIES",
    "SCOPE_TYPES",
    "ATTRIBUTIONS",
    "SOURCES",
    "STATUSES",
    "WEIGHT_AXES",
    "PRIORITY_WEIGHT_PRESETS",
    "STRATEGIES",
    "BeliefEvent",
    "BeliefProjection",
    "ScopedBeliefStore",
    "normalize_weights",
    "weights_for_priority",
]
