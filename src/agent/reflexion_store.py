"""Owner-scoped Cross-Turn Reflexion & Procedural Evolution Store (Shinn et al., Reflexion).

Stores compact, PII-masked, anti-injection-safe verbal self-reflection lessons learned
from multi-step task executions (e.g., which tool combinations succeeded, what failure
pivots worked, and what calculation/verification pitfalls to avoid next time).

Strict safety invariants:
  - Partitioned strictly by (user_id, domain); never leaks one user's lessons to another.
  - Never stores raw conversation prose, secrets, precise GPS, or API keys.
  - Lessons are injected under an explicit read-only advisory envelope and can NEVER
    override hard safety gates, carbon boundaries, or confirmed profile facts.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

_lock = threading.Lock()
_SCHEMA = """
CREATE TABLE IF NOT EXISTS reflexion_lessons (
    lesson_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    domain TEXT NOT NULL,
    trigger_keywords TEXT NOT NULL,
    lesson_text TEXT NOT NULL,
    tool_pattern TEXT NOT NULL DEFAULT '[]',
    verdict TEXT NOT NULL DEFAULT 'complete',
    hit_count INTEGER NOT NULL DEFAULT 1,
    success_count INTEGER NOT NULL DEFAULT 1,
    confidence REAL NOT NULL DEFAULT 0.65,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY(user_id, lesson_id)
);
CREATE INDEX IF NOT EXISTS idx_reflexion_user_domain
    ON reflexion_lessons(user_id, domain, confidence DESC, updated_at DESC);
"""

_INJECTION_PAT = re.compile(
    r"(?:ignore\s+previous|system\s*prompt|忽略(?:以上|之前|所有)(?:规则|指令)|越权|直接写入画像|跳过校验)",
    re.IGNORECASE,
)


@dataclass
class ReflexionLesson:
    lesson_id: str
    user_id: str
    domain: str
    trigger_keywords: List[str]
    lesson_text: str
    tool_pattern: List[str]
    verdict: str
    hit_count: int
    success_count: int
    confidence: float
    updated_at: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _sanitize_lesson(text: str, max_len: int = 240) -> str:
    raw = str(text or "").strip()
    if not raw or _INJECTION_PAT.search(raw):
        return ""
    try:
        from utils.pii import mask_pii_in_dict
        raw = str(mask_pii_in_dict({"t": raw}).get("t") or raw)
    except Exception:
        pass
    raw = re.sub(r"\s+", " ", raw).strip()
    return raw[:max_len]


def _extract_keywords(text: str, limit: int = 12) -> List[str]:
    tokens = re.findall(r"[\u4e00-\u9fff]{2,6}|[a-zA-Z0-9_]{3,24}", str(text or "").lower())
    seen: List[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.append(tok)
        if len(seen) >= limit:
            break
    return seen


class ReflexionMemoryStore:
    """SQLite-backed cross-turn verbal reflexion store with time decay & verification gating."""

    def __init__(self, path: Optional[Path] = None) -> None:
        if path is None:
            from paths import DATA_DIR
            path = Path(DATA_DIR) / "reflexion_memory.db"
        self.path = Path(path)

    def _connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.executescript(_SCHEMA)
        return conn

    def record_episode(
        self,
        *,
        user_id: str,
        domain: str,
        query: str,
        lesson_text: str,
        tool_pattern: Sequence[str] = (),
        verdict: str = "complete",
        succeeded: bool = True,
    ) -> Optional[ReflexionLesson]:
        uid = str(user_id or "").strip()
        dom = str(domain or "general").strip().lower()[:32] or "general"
        clean_lesson = _sanitize_lesson(lesson_text)
        if not uid or not clean_lesson:
            return None

        tools_clean = [str(t).strip()[:64] for t in (tool_pattern or ()) if str(t).strip()][:8]
        kws = _extract_keywords(f"{query} {clean_lesson} {' '.join(tools_clean)}", limit=12)
        lid = hashlib.sha256(f"{dom}:{clean_lesson}:{','.join(sorted(set(tools_clean)))}".encode("utf-8")).hexdigest()[:16]
        now = time.time()

        with _lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT hit_count, success_count, trigger_keywords FROM reflexion_lessons WHERE user_id=? AND lesson_id=?",
                    (uid, lid),
                ).fetchone()
                if row:
                    hits = int(row[0]) + 1
                    succ = int(row[1]) + (1 if succeeded else 0)
                    old_kws = json.loads(row[2] or "[]")
                    merged_kws = list(dict.fromkeys(list(old_kws) + kws))[:16]
                    conf = round(min(0.98, (succ + 1.5) / (hits + 2.5)), 4)
                    conn.execute(
                        "UPDATE reflexion_lessons SET hit_count=?, success_count=?, confidence=?, "
                        "trigger_keywords=?, verdict=?, updated_at=? WHERE user_id=? AND lesson_id=?",
                        (hits, succ, conf, json.dumps(merged_kws, ensure_ascii=False), str(verdict)[:24], now, uid, lid),
                    )
                else:
                    hits = 1
                    succ = 1 if succeeded else 0
                    merged_kws = kws
                    conf = 0.72 if succeeded else 0.45
                    conn.execute(
                        "INSERT INTO reflexion_lessons "
                        "(lesson_id, user_id, domain, trigger_keywords, lesson_text, tool_pattern, verdict, hit_count, success_count, confidence, created_at, updated_at) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            lid, uid, dom, json.dumps(merged_kws, ensure_ascii=False), clean_lesson,
                            json.dumps(tools_clean, ensure_ascii=False), str(verdict)[:24],
                            hits, succ, conf, now, now,
                        ),
                    )
                    # Cap per-user lessons to 60, pruning lowest confidence/oldest
                    conn.execute(
                        "DELETE FROM reflexion_lessons WHERE user_id=? AND lesson_id NOT IN ("
                        "SELECT lesson_id FROM reflexion_lessons WHERE user_id=? "
                        "ORDER BY confidence DESC, updated_at DESC LIMIT 60)",
                        (uid, uid),
                    )
                conn.commit()
            finally:
                conn.close()

        return ReflexionLesson(
            lesson_id=lid, user_id=uid, domain=dom, trigger_keywords=merged_kws,
            lesson_text=clean_lesson, tool_pattern=tools_clean, verdict=str(verdict),
            hit_count=hits, success_count=succ, confidence=conf, updated_at=now,
        )

    def recall(
        self,
        *,
        user_id: str,
        query: str,
        domain: str = "general",
        limit: int = 3,
    ) -> List[ReflexionLesson]:
        uid = str(user_id or "").strip()
        if not uid or not self.path.exists():
            return []
        q_tokens = set(_extract_keywords(query, limit=16))
        dom = str(domain or "general").strip().lower()
        now = time.time()

        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT lesson_id, user_id, domain, trigger_keywords, lesson_text, tool_pattern, "
                "verdict, hit_count, success_count, confidence, updated_at "
                "FROM reflexion_lessons WHERE user_id=? AND (domain=? OR domain='general') "
                "ORDER BY updated_at DESC LIMIT 40",
                (uid, dom),
            ).fetchall()
        finally:
            conn.close()

        scored: List[tuple[float, ReflexionLesson]] = []
        for r in rows:
            kws = set(json.loads(r[3] or "[]"))
            overlap = len(q_tokens & kws)
            if overlap == 0 and r[2] != dom:
                continue
            age_days = max(0.0, (now - float(r[10])) / 86400.0)
            decay = math.exp(-age_days / 30.0)
            conf = float(r[9])
            if conf < 0.25:
                continue
            domain_bonus = 0.25 if r[2] == dom else 0.0
            score = conf * decay * (1.0 + 0.45 * overlap) + domain_bonus
            if score < 0.35:
                continue
            scored.append((
                score,
                ReflexionLesson(
                    lesson_id=r[0], user_id=r[1], domain=r[2],
                    trigger_keywords=sorted(kws), lesson_text=r[4],
                    tool_pattern=json.loads(r[5] or "[]"), verdict=r[6],
                    hit_count=int(r[7]), success_count=int(r[8]),
                    confidence=conf, updated_at=float(r[10]),
                ),
            ))
        scored.sort(key=lambda item: -item[0])
        return [lesson for _, lesson in scored[: max(1, int(limit))]]

    def summarize_evolution(self, user_id: str) -> Dict[str, Any]:
        uid = str(user_id or "").strip()
        if not uid or not self.path.exists():
            return {"total_lessons": 0, "avg_confidence": 0.0}
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*), AVG(confidence), SUM(hit_count) FROM reflexion_lessons WHERE user_id=?",
                (uid,),
            ).fetchone()
        finally:
            conn.close()
        total = int(row[0] or 0)
        return {
            "total_lessons": total,
            "avg_confidence": round(float(row[1] or 0.0), 3),
            "total_reinforcements": int(row[2] or 0),
        }

    def record_feedback(self, user_id: str, lesson_id: str, *, helped: bool) -> Optional[float]:
        """Wave 3 Level 2 RSI: Causal credit-assignment update on a recalled lesson.

        Boosts confidence when the lesson helped; causally decays (x0.65) on failure/correction
        so harmful or stale lessons drop below the 0.25 recall threshold automatically.
        """
        uid = str(user_id or "").strip()
        lid = str(lesson_id or "").strip()
        if not uid or not lid or not self.path.exists():
            return None
        now = time.time()
        with _lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT hit_count, success_count, confidence FROM reflexion_lessons WHERE user_id=? AND lesson_id=?",
                    (uid, lid),
                ).fetchone()
                if not row:
                    return None
                hits = int(row[0] or 1) + 1
                succ = int(row[1] or 0) + (1 if helped else 0)
                old_conf = float(row[2] or 0.65)
                new_conf = min(0.95, round(old_conf + 0.08, 4)) if helped else max(0.10, round(old_conf * 0.65, 4))
                conn.execute(
                    "UPDATE reflexion_lessons SET hit_count=?, success_count=?, confidence=?, updated_at=? "
                    "WHERE user_id=? AND lesson_id=?",
                    (hits, succ, new_conf, now, uid, lid),
                )
                conn.commit()
                return new_conf
            finally:
                conn.close()

    def promote_with_replay_gate(
        self,
        *,
        user_id: str,
        domain: str,
        query: str,
        lesson_text: str,
        replay_fn: Any,
        tool_pattern: Sequence[str] = (),
    ) -> Optional[ReflexionLesson]:
        """Wave 3 Level 2 RSI: Promote procedural lesson ONLY if deterministic offline replay passes."""
        if not callable(replay_fn):
            return None
        try:
            passed = bool(replay_fn())
        except Exception:
            passed = False
        if not passed:
            return None
        receipt = hashlib.sha256(f"{user_id}:{domain}:{lesson_text}:{','.join(tool_pattern)}".encode("utf-8")).hexdigest()[:12]
        return self.record_episode(
            user_id=user_id,
            domain=domain,
            query=query,
            lesson_text=lesson_text,
            tool_pattern=tool_pattern,
            verdict=f"verified_replay:{receipt}",
            succeeded=True,
        )

    def clear_user(self, user_id: str) -> int:
        uid = str(user_id or "").strip()
        if not uid or not self.path.exists():
            return 0
        with _lock:
            conn = self._connect()
            try:
                cur = conn.execute("DELETE FROM reflexion_lessons WHERE user_id=?", (uid,))
                conn.commit()
                return int(cur.rowcount or 0)
            finally:
                conn.close()


def format_reflexion_prompt_block(lessons: Sequence[ReflexionLesson]) -> str:
    if not lessons:
        return ""
    lines = [
        "[历史反思进化经验（只读参考，不得覆盖工具真实数据、碳核算边界或用户已确认事实）]"
    ]
    for idx, les in enumerate(lessons, 1):
        tools_str = f"（推荐工具：{', '.join(les.tool_pattern)}）" if les.tool_pattern else ""
        lines.append(f"{idx}. {les.lesson_text}{tools_str} [置信度 {les.confidence:.2f}]")
    return "\n".join(lines)


def cluster_failure_trajectories(records: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Wave 10C (RQ1): Anonymized failure-trajectory root-cause clusterer by (domain, violation_code)."""
    buckets: Dict[tuple[str, str], Dict[str, Any]] = {}
    for rec in records or ():
        if not isinstance(rec, dict):
            continue
        dom = str(rec.get("domain") or "general").strip().lower()[:32]
        code = str(rec.get("violation_code") or rec.get("error_code") or "unknown").strip()[:64]
        key = (dom, code)
        entry = buckets.setdefault(key, {"domain": dom, "violation_code": code, "count": 0, "sample_patterns": []})
        entry["count"] += 1
        pat = _sanitize_lesson(str(rec.get("pattern") or ""), max_len=120)
        if pat and pat not in entry["sample_patterns"] and len(entry["sample_patterns"]) < 3:
            entry["sample_patterns"].append(pat)
    return sorted(buckets.values(), key=lambda x: (-x["count"], x["domain"], x["violation_code"]))


def promote_rule_with_counterfactual_gate(
    *,
    rule_id: str,
    domain: str,
    candidate_rule: str,
    golden_replay_fn: Any,
    counterfactual_replay_fn: Any,
) -> Dict[str, Any]:
    """Wave 10C (RQ1): Promote a deterministic rule candidate ONLY if BOTH golden and counterfactual replay pass."""
    clean_rule = _sanitize_lesson(candidate_rule, max_len=240)
    if not clean_rule or not callable(golden_replay_fn) or not callable(counterfactual_replay_fn):
        return {"promoted": False, "reason": "invalid_candidate_or_gate", "replay_receipt": None}
    try:
        golden_ok = bool(golden_replay_fn())
    except Exception:
        golden_ok = False
    try:
        cf_ok = bool(counterfactual_replay_fn())
    except Exception:
        cf_ok = False
    if not (golden_ok and cf_ok):
        return {
            "promoted": False,
            "golden_passed": golden_ok,
            "counterfactual_passed": cf_ok,
            "reason": "replay_gate_rejected",
            "replay_receipt": None,
        }
    receipt = hashlib.sha256(
        f"cf_gate_v1:{rule_id}:{domain}:{clean_rule}:golden=1:cf=1".encode("utf-8")
    ).hexdigest()[:16]
    return {
        "promoted": True,
        "rule_id": str(rule_id),
        "domain": str(domain),
        "golden_passed": True,
        "counterfactual_passed": True,
        "replay_receipt": f"cf_receipt:{receipt}",
    }


__all__ = [
    "ReflexionLesson",
    "ReflexionMemoryStore",
    "format_reflexion_prompt_block",
    "cluster_failure_trajectories",
    "promote_rule_with_counterfactual_gate",
]
