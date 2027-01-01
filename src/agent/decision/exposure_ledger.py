"""Exposure & Choice Ledger: cleanly separates what the system showed from what the user chose.

Directly supports Thesis RQ2 (Review Items 03 & 06):
  - Records full candidate pool, per-item exclusion reasons & undo tokens, feasible set,
    ranked order, actually shown top-K, expired/recovered actions, and subsequent user choice.
  - Separates in-recommendation choices from neutral full-set independent choices so
    exposure bias can be measured rather than conflated with preference drift.
"""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Mapping, Optional, Sequence
import uuid

import paths

_DDL = """
CREATE TABLE IF NOT EXISTS exposure_records (
    decision_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL DEFAULT '',
    turn_id TEXT NOT NULL DEFAULT '',
    domain TEXT NOT NULL,
    strategy TEXT NOT NULL,
    ranking_mode TEXT NOT NULL,
    priority TEXT NOT NULL DEFAULT 'balanced',
    weights_json TEXT NOT NULL DEFAULT '{}',
    full_candidates_json TEXT NOT NULL,
    excluded_json TEXT NOT NULL,
    feasible_json TEXT NOT NULL,
    ranked_json TEXT NOT NULL,
    shown_top_k_json TEXT NOT NULL,
    recovered_json TEXT NOT NULL DEFAULT '[]',
    choice_status TEXT NOT NULL DEFAULT 'pending',
    selected_ids_json TEXT NOT NULL DEFAULT '[]',
    independent_choice_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_exposure_user_domain
    ON exposure_records(user_id, domain, created_at);
"""


@dataclass
class ExposureRecord:
    decision_id: str
    user_id: str
    domain: str
    strategy: str
    ranking_mode: str
    priority: str
    weights: Dict[str, float]
    full_candidates: List[str]
    excluded: List[Dict[str, Any]]
    feasible: List[str]
    ranked: List[str]
    shown_top_k: List[str]
    recovered: List[Dict[str, Any]] = field(default_factory=list)
    choice_status: str = "pending"  # pending | chosen | no_choice | not_replied
    selected_ids: List[str] = field(default_factory=list)
    independent_choice_ids: List[str] = field(default_factory=list)
    session_id: str = ""
    turn_id: str = ""
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ExposureChoiceLedger:
    """Account-isolated SQLite ledger of recommendation exposure and user choices."""

    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else (paths.DATA_DIR / "exposure_ledger.db")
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

    def log_exposure(
        self,
        *,
        user_id: str,
        domain: str,
        strategy: str,
        ranking_mode: str,
        priority: str,
        weights: Mapping[str, float],
        full_candidates: Sequence[str],
        excluded: Sequence[Mapping[str, Any]],
        feasible: Sequence[str],
        ranked: Sequence[str],
        shown_top_k: Sequence[str],
        recovered: Sequence[Mapping[str, Any]] = (),
        session_id: str = "",
        turn_id: str = "",
        decision_id: Optional[str] = None,
    ) -> ExposureRecord:
        did = decision_id or f"exp-{uuid.uuid4().hex[:14]}"
        now = datetime.now(timezone.utc).isoformat()
        rec = ExposureRecord(
            decision_id=did,
            user_id=str(user_id),
            domain=str(domain),
            strategy=str(strategy),
            ranking_mode=str(ranking_mode),
            priority=str(priority),
            weights=dict(weights),
            full_candidates=list(full_candidates),
            excluded=[dict(x) for x in excluded],
            feasible=list(feasible),
            ranked=list(ranked),
            shown_top_k=list(shown_top_k),
            recovered=[dict(x) for x in recovered],
            session_id=str(session_id or ""),
            turn_id=str(turn_id or ""),
            created_at=now,
        )
        with closing(self._connect()) as conn:
            conn.execute(
                """INSERT INTO exposure_records (
                    decision_id, user_id, session_id, turn_id, domain, strategy,
                    ranking_mode, priority, weights_json, full_candidates_json,
                    excluded_json, feasible_json, ranked_json, shown_top_k_json,
                    recovered_json, choice_status, selected_ids_json,
                    independent_choice_ids_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rec.decision_id, rec.user_id, rec.session_id, rec.turn_id,
                    rec.domain, rec.strategy, rec.ranking_mode, rec.priority,
                    json.dumps(rec.weights, ensure_ascii=False),
                    json.dumps(rec.full_candidates, ensure_ascii=False),
                    json.dumps(rec.excluded, ensure_ascii=False),
                    json.dumps(rec.feasible, ensure_ascii=False),
                    json.dumps(rec.ranked, ensure_ascii=False),
                    json.dumps(rec.shown_top_k, ensure_ascii=False),
                    json.dumps(rec.recovered, ensure_ascii=False),
                    rec.choice_status, "[]", "[]", rec.created_at,
                ),
            )
            conn.commit()
        return rec

    def record_choice(
        self,
        *,
        user_id: str,
        decision_id: str,
        choice_status: str,
        selected_ids: Sequence[str] = (),
        independent_choice_ids: Optional[Sequence[str]] = None,
    ) -> bool:
        if choice_status not in ("chosen", "no_choice", "not_replied"):
            raise ValueError(f"invalid choice_status: {choice_status!r}")
        with closing(self._connect()) as conn:
            if independent_choice_ids is not None:
                res = conn.execute(
                    "UPDATE exposure_records SET choice_status=?, selected_ids_json=?, "
                    "independent_choice_ids_json=? WHERE decision_id=? AND user_id=?",
                    (
                        choice_status,
                        json.dumps(list(selected_ids), ensure_ascii=False),
                        json.dumps(list(independent_choice_ids), ensure_ascii=False),
                        decision_id,
                        str(user_id),
                    ),
                )
            else:
                res = conn.execute(
                    "UPDATE exposure_records SET choice_status=?, selected_ids_json=? "
                    "WHERE decision_id=? AND user_id=?",
                    (
                        choice_status,
                        json.dumps(list(selected_ids), ensure_ascii=False),
                        decision_id,
                        str(user_id),
                    ),
                )
            conn.commit()
            return res.rowcount == 1

    def list_records(self, user_id: str, *, domain: Optional[str] = None, limit: int = 50) -> List[ExposureRecord]:
        with closing(self._connect()) as conn:
            if domain:
                rows = conn.execute(
                    "SELECT * FROM exposure_records WHERE user_id=? AND domain=? ORDER BY created_at DESC LIMIT ?",
                    (str(user_id), domain, max(1, min(limit, 500))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM exposure_records WHERE user_id=? ORDER BY created_at DESC LIMIT ?",
                    (str(user_id), max(1, min(limit, 500))),
                ).fetchall()
        return [
            ExposureRecord(
                decision_id=r["decision_id"],
                user_id=r["user_id"],
                session_id=r["session_id"],
                turn_id=r["turn_id"],
                domain=r["domain"],
                strategy=r["strategy"],
                ranking_mode=r["ranking_mode"],
                priority=r["priority"],
                weights=json.loads(r["weights_json"]),
                full_candidates=json.loads(r["full_candidates_json"]),
                excluded=json.loads(r["excluded_json"]),
                feasible=json.loads(r["feasible_json"]),
                ranked=json.loads(r["ranked_json"]),
                shown_top_k=json.loads(r["shown_top_k_json"]),
                recovered=json.loads(r["recovered_json"]),
                choice_status=r["choice_status"],
                selected_ids=json.loads(r["selected_ids_json"]),
                independent_choice_ids=json.loads(r["independent_choice_ids_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]


__all__ = ["ExposureRecord", "ExposureChoiceLedger"]
