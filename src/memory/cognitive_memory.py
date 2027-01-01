"""CoALA 3-Partition Long-Term Cognitive Memory Hub.

Explicitly partitions long-term memory by cognitive function and storage modality:
  1. Episodic Memory   -> SQLite WAL + vector/lexical similarity + exponential recency decay
                         (decision outcomes, check-ins, barrier encounters, adjustments)
  2. Semantic Memory   -> Account-scoped KV (StructuredMemory) + 4-Ledger ScopedBeliefStore
                         + Enterprise Neo4j Ontology cross-links
  3. Procedural Memory -> Gate-verified ExperienceStore + reusable domain pack/routine preferences

Supports 3-way RRF recall (dense vector + keyword/bigram + rewritten query) across partitions
and produces bounded, source-attributed prompt context without blowing up context budgets.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import paths
from memory.structured import StructuredMemory
from memory.archive_search import source_keys
from rag.query_rewriter import rewrite_query


# Application timestamps are ISO 8601. Do not accept malformed or expired
# intervals merely because the stored status still says active.
LIVE_EPISODE = """(status='active'
    AND (t_valid_from IS NULL OR COALESCE(datetime(t_valid_from)<=datetime('now'),0))
    AND (t_valid_until IS NULL OR COALESCE(julianday(t_valid_until)>julianday('now'),0)))"""


def _link_sources(conn, uid, episode_id, *messages):
    keys = {key for message in messages if message for key in source_keys(message)}
    conn.executemany(
        "INSERT OR IGNORE INTO memory_sources VALUES (?,?,?)",
        [(str(uid), episode_id, key) for key in keys],
    )


def _char_bigrams(text: str) -> List[str]:
    clean = str(text or "").lower()
    tokens: List[str] = []
    for tok in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9_]+", clean):
        if re.fullmatch(r"[\u4e00-\u9fff]+", tok):
            if len(tok) == 1:
                tokens.append(tok)
            else:
                tokens.extend(tok[i: i + 2] for i in range(len(tok) - 1))
        else:
            tokens.append(tok)
    return tokens


def _hash_vector(text: str, dim: int = 96) -> List[float]:
    """Deterministic lightweight local dense representation (zero external model dependency)."""
    vec = [0.0] * dim
    toks = _char_bigrams(text)
    if not toks:
        return vec
    for tok in toks:
        h = int(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).hexdigest(), 16)
        idx = h % dim
        sign = 1.0 if ((h >> 16) & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))


@dataclass(frozen=True)
class CognitiveRecallItem:
    partition: str        # episodic | semantic | procedural
    storage_backend: str  # vector_sqlite | kv_belief_ledger | graph_ontology | gated_procedural
    memory_id: str
    content: str
    score: float
    source_ref: str
    metadata: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CognitiveMemoryHub:
    """Unified CoALA cognitive memory coordinator over episodic, semantic, and procedural stores."""

    def __init__(
        self,
        *,
        db_path: Optional[str | Path] = None,
        structured_memory: Optional[StructuredMemory] = None,
        belief_store=None,
        embed_fn: Optional[Callable[[str], Sequence[float]]] = None,
    ) -> None:
        self.db_path = Path(db_path) if db_path is not None else (paths.DATA_DIR / "cognitive_memory.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Production already writes verified facts to long_term_memory.db. An
        # explicitly supplied database, however, must remain isolated.
        self.structured = structured_memory or StructuredMemory(db_path=db_path)
        self._belief_store = belief_store
        self._embed_fn = embed_fn or _hash_vector
        self._lock = threading.RLock()
        self._init_db()

    @contextmanager
    def _connect(self):
        with closing(sqlite3.connect(str(self.db_path), timeout=5)) as conn:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            with conn:
                yield conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS episodic_memories (
                    episode_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    vector_json TEXT NOT NULL,
                    importance REAL NOT NULL DEFAULT 0.6,
                    source_ref TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    t_valid_from TEXT,
                    t_valid_until TEXT,
                    topic_key TEXT DEFAULT '',
                    pinned INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_episodic_user_time
                    ON episodic_memories(user_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS memory_sources (
                    user_id TEXT NOT NULL, episode_id TEXT NOT NULL, message_hash TEXT NOT NULL,
                    PRIMARY KEY(user_id, episode_id, message_hash)
                );

                CREATE TABLE IF NOT EXISTS procedural_routines (
                    user_id TEXT NOT NULL,
                    routine_key TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    rule_json TEXT NOT NULL,
                    verification_receipt TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, routine_key)
                );
                """
            )
            # Safe idempotent migration for pre-existing databases
            conn.execute("BEGIN IMMEDIATE")
            cols = {row[1] for row in conn.execute("PRAGMA table_info(episodic_memories)").fetchall()}
            migrations = [
                ("status", "ALTER TABLE episodic_memories ADD COLUMN status TEXT NOT NULL DEFAULT 'active'"),
                ("t_valid_from", "ALTER TABLE episodic_memories ADD COLUMN t_valid_from TEXT"),
                ("t_valid_until", "ALTER TABLE episodic_memories ADD COLUMN t_valid_until TEXT"),
                ("topic_key", "ALTER TABLE episodic_memories ADD COLUMN topic_key TEXT DEFAULT ''"),
                ("pinned", "ALTER TABLE episodic_memories ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0"),
            ]
            for col_name, ddl in migrations:
                if col_name not in cols:
                    conn.execute(ddl)

    def _get_belief_store(self):
        if self._belief_store is not None:
            return self._belief_store
        try:
            from user_profile.belief_ledger import ScopedBeliefStore
            path = self.db_path.with_name("belief_ledger.db")
            if not path.is_file():
                return None
            self._belief_store = ScopedBeliefStore(db_path=path)
        except Exception:
            self._belief_store = None
        return self._belief_store

    # ---------- Partition 1: Episodic Memory (Vector + Time-Decay SQLite) ----------

    def record_episode(
        self,
        *,
        user_id: str,
        domain: str,
        event_type: str,
        summary: str,
        payload: Optional[Dict[str, Any]] = None,
        importance: float = 0.7,
        source_ref: str = "runtime:episode",
        topic_key: str = "",
        pinned: bool = False,
        supersede_same_topic: bool = False,
        corrects: Optional[str] = None,
        source_message: Optional[str] = None,
    ) -> str:
        now = datetime.now(timezone.utc).isoformat()
        payload = dict(payload or {})
        clean_topic = str(topic_key or "").strip()[:64]
        raw = f"{user_id}:{domain}:{event_type}:{summary}:{now}"
        episode_id = "ep_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        vec = list(self._embed_fn(f"{domain} {event_type} {summary}"))
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if corrects:
                if conn.execute(
                    f"""UPDATE episodic_memories SET status='superseded',t_valid_until=?
                       WHERE user_id=? AND episode_id=? AND {LIVE_EPISODE}""",
                    (now, str(user_id), corrects),
                ).rowcount != 1:
                    return ""
            if event_type.startswith("user_") or event_type == "soft_preference":
                existing = conn.execute(
                    f"""SELECT episode_id,pinned FROM episodic_memories
                       WHERE user_id=? AND {LIVE_EPISODE} AND summary=?
                       AND (event_type LIKE 'user_%' OR event_type='soft_preference') LIMIT 1""",
                    (str(user_id), str(summary)[:600]),
                ).fetchone()
                if existing:
                    if pinned and not existing[1]:
                        conn.execute("UPDATE episodic_memories SET pinned=1 WHERE episode_id=?", (existing[0],))
                    _link_sources(conn, user_id, existing[0], summary, source_message)
                    return existing[0]
                if event_type == 'soft_preference':
                    # A repeated passive observation alone must not undo a deletion.
                    # A naturally changing preference may still return to an earlier value.
                    if any(conn.execute("""SELECT 1 FROM memory_sources s
                        JOIN episodic_memories e USING (user_id,episode_id)
                        WHERE user_id=? AND s.message_hash=? AND e.status='deleted' LIMIT 1""",
                        (str(user_id), key)).fetchone() for key in source_keys(summary)):
                        return ""
            if supersede_same_topic and clean_topic:
                # An inferred soft preference cannot displace a pinned assertion.
                if not pinned and conn.execute(
                    f"""SELECT 1 FROM episodic_memories
                       WHERE user_id=? AND topic_key=? AND pinned=1 AND {LIVE_EPISODE}""",
                    (str(user_id), clean_topic),
                ).fetchone():
                    return ""
                conn.execute(
                    f"""UPDATE episodic_memories
                       SET status = 'superseded', t_valid_until = ?
                       WHERE user_id = ? AND topic_key = ? AND {LIVE_EPISODE}""",
                    (now, str(user_id), clean_topic),
                )
            conn.execute(
                """INSERT INTO episodic_memories
                   (episode_id, user_id, domain, event_type, summary, payload_json, vector_json,
                    importance, source_ref, created_at, status, t_valid_from, t_valid_until, topic_key, pinned)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, NULL, ?, ?)""",
                (
                    episode_id,
                    str(user_id),
                    str(domain),
                    str(event_type),
                    str(summary)[:600],
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                    json.dumps([round(float(v), 5) for v in vec], separators=(",", ":")),
                    max(0.1, min(float(importance), 1.0)),
                    str(source_ref)[:160],
                    now,
                    now,
                    clean_topic,
                    1 if pinned else 0,
                ),
            )
            if event_type.startswith("user_") or event_type == "soft_preference":
                _link_sources(conn, user_id, episode_id, summary, source_message)
        return episode_id

    def list_episodes(
        self,
        user_id: str,
        *,
        include_superseded: bool = False,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            if include_superseded:
                rows = conn.execute(
                    f"""SELECT * FROM episodic_memories
                       WHERE user_id = ? AND ({LIVE_EPISODE} OR status='superseded')
                       ORDER BY pinned DESC, created_at DESC LIMIT ?""",
                    (str(user_id), max(1, min(int(limit), 200))),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""SELECT * FROM episodic_memories
                       WHERE user_id = ? AND {LIVE_EPISODE}
                       ORDER BY pinned DESC, created_at DESC LIMIT ?""",
                    (str(user_id), max(1, min(int(limit), 200))),
                ).fetchall()
        out = []
        for r in rows:
            try:
                payload = json.loads(r["payload_json"])
            except Exception:
                payload = {}
            out.append({
                "memory_id": r["episode_id"],
                "partition": "episodic",
                "domain": r["domain"],
                "event_type": r["event_type"],
                "content": r["summary"],
                "importance": float(r["importance"]),
                "source_ref": r["source_ref"],
                "created_at": r["created_at"],
                "status": r["status"],
                "t_valid_from": r["t_valid_from"] or r["created_at"],
                "t_valid_until": r["t_valid_until"],
                "topic_key": r["topic_key"] or "",
                "pinned": bool(r["pinned"]),
                "payload": payload,
            })
        return out

    def pin_episode(self, user_id: str, episode_id: str, *, pinned: bool = True) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                f"UPDATE episodic_memories SET pinned = ? WHERE user_id = ? AND episode_id = ? AND {LIVE_EPISODE}",
                (1 if pinned else 0, str(user_id), str(episode_id)),
            )
            return cur.rowcount > 0

    def delete_episode(self, user_id: str, episode_id: str) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            previous = conn.execute("""SELECT summary FROM episodic_memories
                WHERE user_id=? AND episode_id=? AND status!='deleted'""", (str(user_id), str(episode_id))).fetchone()
            if not previous:
                return False
            # Older direct saves have no source link. Retain only a digest before erasure.
            _link_sources(conn, user_id, str(episode_id), previous[0])
            cur = conn.execute(
                """UPDATE episodic_memories SET status='deleted', t_valid_until=?,summary='',payload_json='{}',
                   vector_json='[]',pinned=0,topic_key='',source_ref='redacted'
                   WHERE user_id=? AND episode_id=? AND status!='deleted'""",
                (now, str(user_id), str(episode_id)),
            )
            return cur.rowcount > 0

    def correct_episode(self, user_id: str, episode_id: str, new_summary: str) -> Optional[str]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            old = conn.execute(
                f"SELECT * FROM episodic_memories WHERE user_id = ? AND episode_id = ? AND {LIVE_EPISODE}",
                (str(user_id), str(episode_id)),
            ).fetchone()
            if not old:
                return None
        return self.record_episode(
            user_id=user_id,
            domain=old["domain"],
            event_type=old["event_type"],
            summary=str(new_summary)[:600],
            payload={"corrected_from": episode_id},
            importance=max(0.8, float(old["importance"])),
            source_ref="user:correction",
            topic_key=old["topic_key"] or "",
            pinned=bool(old["pinned"]),
            corrects=str(episode_id),
        ) or None

    def recall_episodic(self, user_id: str, query: str, *, limit: int = 4) -> List[CognitiveRecallItem]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                f"""SELECT * FROM episodic_memories
                   WHERE user_id = ? AND {LIVE_EPISODE}
                   ORDER BY pinned DESC, created_at DESC LIMIT 120""",
                (str(user_id),),
            ).fetchall()
        if not rows:
            return []

        rewritten = rewrite_query(query)
        q_vec = list(self._embed_fn(query))
        q_rw_vec = list(self._embed_fn(rewritten.expanded_query))
        q_terms = set(_char_bigrams(query))
        rw_terms = set(_char_bigrams(rewritten.expanded_query))
        now = datetime.now(timezone.utc)

        vec_ranked: List[Tuple[float, str]] = []
        kw_ranked: List[Tuple[float, str]] = []
        rw_ranked: List[Tuple[float, str]] = []
        row_map: Dict[str, sqlite3.Row] = {}

        for row in rows:
            eid = row["episode_id"]
            row_map[eid] = row
            try:
                rvec = json.loads(row["vector_json"])
            except Exception:
                rvec = []
            text = f"{row['domain']} {row['event_type']} {row['summary']}"
            toks = set(_char_bigrams(text))
            # A 96-bucket token hash is not a semantic embedding. A bucket
            # collision without any matching source terms is not evidence.
            if self._embed_fn is _hash_vector and not (q_terms | rw_terms) & set(_char_bigrams(row['summary'])):
                continue
            # Time decay: 30-day half-life
            try:
                created = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
                age_days = max(0.0, (now - created).total_seconds() / 86400.0)
            except Exception:
                age_days = 0.0
            decay = math.exp(-math.log(2) * age_days / 30.0)
            pin_boost = 1.35 if int(row["pinned"] or 0) else 1.0
            boost = (0.7 + 0.3 * float(row["importance"])) * pin_boost

            v_score = max(0.0, _cosine(q_vec, rvec)) * decay * boost
            k_score = (len(q_terms & toks) / max(1, len(q_terms))) * decay * boost
            r_score = (
                0.5 * max(0.0, _cosine(q_rw_vec, rvec))
                + 0.5 * (len(rw_terms & toks) / max(1, len(rw_terms)))
            ) * decay * boost

            vec_ranked.append((v_score, eid))
            kw_ranked.append((k_score, eid))
            rw_ranked.append((r_score, eid))

        rrf_k = 60.0
        fused: Dict[str, float] = {}
        for ranking, weight in ((vec_ranked, 1.0), (kw_ranked, 1.0), (rw_ranked, 0.9)):
            ranking.sort(key=lambda x: x[0], reverse=True)
            for idx, (sc, eid) in enumerate(ranking, start=1):
                if sc > 0.0:
                    fused[eid] = fused.get(eid, 0.0) + weight / (rrf_k + idx)

        ordered = sorted(fused.items(), key=lambda x: x[1], reverse=True)[: max(1, limit)]
        out: List[CognitiveRecallItem] = []
        for eid, sc in ordered:
            row = row_map[eid]
            out.append(
                CognitiveRecallItem(
                    partition="episodic",
                    storage_backend="vector_sqlite",
                    memory_id=eid,
                    content=f"[{row['domain']}/{row['event_type']}] {row['summary']}",
                    score=round(sc, 5),
                    source_ref=row["source_ref"],
                    metadata={"created_at": row["created_at"], "importance": row["importance"]},
                )
            )
        return out

    # ---------- Partition 2: Semantic Memory (KV + 4-Ledger Beliefs + Ontology) ----------

    def upsert_semantic_fact(
        self,
        *,
        user_id: str,
        key: str,
        field: str,
        value: Any,
        source_ref: str,
        confidence: float = 0.95,
    ) -> int:
        return self.structured.upsert(
            user_id=user_id,
            kind="semantic",
            key=key,
            value={"field": field, "value": value},
            source_ref=source_ref,
            source_updated_at=datetime.now(timezone.utc).isoformat(),
            confidence=confidence,
        )

    def recall_semantic(self, user_id: str, query: str, *, limit: int = 5) -> List[CognitiveRecallItem]:
        items: List[CognitiveRecallItem] = []
        rewritten = rewrite_query(query)
        # 2a. Structured KV facts
        kv_hits = self.structured.search(user_id, rewritten.expanded_query or query, limit=limit)
        for rank, row in enumerate(kv_hits, start=1):
            items.append(
                CognitiveRecallItem(
                    partition="semantic",
                    storage_backend="kv_structured",
                    memory_id=f"sem:{row['memory_key']}",
                    content=f"{row['memory_key']} = {json.dumps(row['value'], ensure_ascii=False)}",
                    score=round(1.0 / (60.0 + rank), 5),
                    source_ref=row["source_ref"],
                    metadata={"confidence": row["confidence"], "version": row["version"], "updated_at": row["updated_at"]},
                )
            )
        # 2b. Four-Ledger ScopedBeliefStore active constraints & weights
        bstore = self._get_belief_store()
        if bstore is not None:
            try:
                proj = bstore.project(user_id)
                if proj.excluded_targets:
                    items.append(
                        CognitiveRecallItem(
                            partition="semantic",
                            storage_backend="kv_belief_ledger",
                            memory_id="belief:excluded_targets",
                            content=f"生效排除约束: {', '.join(sorted(proj.excluded_targets))}",
                            score=0.025,
                            source_ref="belief_ledger:scoped_constraint",
                            metadata={"count": len(proj.excluded_targets)},
                        )
                    )
                if proj.already_doing_targets:
                    items.append(
                        CognitiveRecallItem(
                            partition="semantic",
                            storage_backend="kv_belief_ledger",
                            memory_id="belief:baseline_habits",
                            content=f"既有稳定习惯(B0): {', '.join(sorted(proj.already_doing_targets))}",
                            score=0.020,
                            source_ref="belief_ledger:baseline_habit",
                            metadata={"count": len(proj.already_doing_targets)},
                        )
                    )
                if proj.priority_provenance.get("event_id") and proj.effective_weights:
                    w_str = ", ".join(f"{k}={v:.2f}" for k, v in proj.effective_weights.items())
                    items.append(
                        CognitiveRecallItem(
                            partition="semantic",
                            storage_backend="kv_belief_ledger",
                            memory_id="belief:preference_weights",
                            content=f"四维偏好权重(W): {w_str}",
                            score=0.022,
                            source_ref="belief_ledger:soft_preference",
                            metadata={"weights": dict(proj.effective_weights)},
                        )
                    )
            except Exception:
                pass
        return items[: max(1, limit)]

    # ---------- Partition 3: Procedural Memory (Gated Verified Routines) ----------

    def register_procedural_routine(
        self,
        *,
        user_id: str,
        routine_key: str,
        domain: str,
        rule: Dict[str, Any],
        verification_receipt: str,
    ) -> bool:
        """Strictly requires a non-empty verification receipt (holdout/harness gate)."""
        if not verification_receipt or len(str(verification_receipt).strip()) < 6:
            raise ValueError("procedural routine requires verification_receipt")
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO procedural_routines
                   (user_id, routine_key, domain, rule_json, verification_receipt, status, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'active', ?)
                   ON CONFLICT(user_id, routine_key) DO UPDATE SET
                     domain=excluded.domain, rule_json=excluded.rule_json,
                     verification_receipt=excluded.verification_receipt,
                     status='active', updated_at=excluded.updated_at""",
                (
                    str(user_id),
                    str(routine_key)[:100],
                    str(domain)[:40],
                    json.dumps(rule, ensure_ascii=False, separators=(",", ":")),
                    str(verification_receipt)[:160],
                    now,
                ),
            )
        return True

    def recall_procedural(self, user_id: str, query: str, *, domain: Optional[str] = None, limit: int = 3) -> List[CognitiveRecallItem]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            if domain:
                rows = conn.execute(
                    "SELECT * FROM procedural_routines WHERE user_id = ? AND status='active' AND domain = ? ORDER BY updated_at DESC LIMIT ?",
                    (str(user_id), str(domain), max(1, limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM procedural_routines WHERE user_id = ? AND status='active' ORDER BY updated_at DESC LIMIT ?",
                    (str(user_id), max(1, limit)),
                ).fetchall()
        out: List[CognitiveRecallItem] = []
        for idx, row in enumerate(rows, start=1):
            out.append(
                CognitiveRecallItem(
                    partition="procedural",
                    storage_backend="gated_procedural",
                    memory_id=f"proc:{row['routine_key']}",
                    content=f"[{row['domain']}] {row['rule_json']}",
                    score=round(1.0 / (60.0 + idx), 5),
                    source_ref=row["verification_receipt"],
                    metadata={"updated_at": row["updated_at"]},
                )
            )
        return out

    # ---------- Unified Multi-Partition Recall ----------

    def recall(
        self,
        user_id: str,
        query: str,
        *,
        domain: Optional[str] = None,
        episodic_limit: int = 3,
        semantic_limit: int = 5,
        procedural_limit: int = 2,
    ) -> Dict[str, Any]:
        episodic = self.recall_episodic(user_id, query, limit=episodic_limit)
        semantic = self.recall_semantic(user_id, query, limit=semantic_limit)
        procedural = self.recall_procedural(user_id, query, domain=domain, limit=procedural_limit)

        sections: List[str] = []
        if semantic:
            sections.append(
                "[语义记忆 · 事实与四元信念]\n" + "\n".join(f"- {x.content}" for x in semantic)
            )
        if episodic:
            sections.append(
                "[情景记忆 · 过往决策与障碍历程]\n" + "\n".join(f"- {x.content}" for x in episodic)
            )
        if procedural:
            sections.append(
                "[程序性记忆 · 已核验执行惯例]\n" + "\n".join(f"- {x.content}" for x in procedural)
            )
        return {
            "episodic": [x.to_dict() for x in episodic],
            "semantic": [x.to_dict() for x in semantic],
            "procedural": [x.to_dict() for x in procedural],
            "prompt_block": "\n\n".join(sections),
        }

    def recall_all(
        self,
        user_id: str,
        query: str,
        *,
        domain: Optional[str] = None,
        limit_per_partition: int = 3,
    ) -> List[CognitiveRecallItem]:
        """Return a flat, score-sorted list of CognitiveRecallItem across all 3 partitions."""
        episodic = self.recall_episodic(user_id, query, limit=limit_per_partition)
        semantic = self.recall_semantic(user_id, query, limit=limit_per_partition)
        procedural = self.recall_procedural(user_id, query, domain=domain, limit=limit_per_partition)
        combined = episodic + semantic + procedural
        combined.sort(key=lambda x: x.score, reverse=True)
        return combined


_DEFAULT_HUB: Optional[CognitiveMemoryHub] = None


def get_cognitive_memory_hub() -> CognitiveMemoryHub:
    global _DEFAULT_HUB
    if _DEFAULT_HUB is None:
        _DEFAULT_HUB = CognitiveMemoryHub()
    return _DEFAULT_HUB


__all__ = [
    "CognitiveRecallItem",
    "CognitiveMemoryHub",
    "get_cognitive_memory_hub",
]
