"""
Query Cache — P6.C

按 (标准化 query + 画像指纹) 缓存 LLM 响应(message + suggestions),
1h TTL,画像更新触发 invalidate。

不缓存:
- knowledge_refs(实时 RAG 检索,KB 更新后可能变)
- recommendations(画像变化会改推荐)
- profile_updates(每次都要回写)
- conversation_id / timestamp(每次唯一)
- memory_hints(记忆召回实时)
- personalization_info(画像快照)

metrics:暴露 hit / miss / size / hit_rate 给 /api/metrics(P5-B)
invalidation:订阅画像更新事件,清除该 user_id 的所有缓存
"""

import hashlib
from contextlib import closing
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from paths import DATA_DIR

logger = logging.getLogger(__name__)


# ========== 缓存键构造 ==========


def _normalize_query(query: str) -> str:
    """Normalize ordinary text without truncating or corrupting quantities."""
    import re

    s = query.strip().lower()
    s = re.sub(r"[\s　]+", " ", s)  # 多个空白 → 1 个
    # Decimal points, signs, ratios and structured JSON context have meaning.
    # Preserve punctuation for numeric input; never merge 1.5 and 15 or -5/5.
    if not re.search(r"\d", s):
        s = re.sub(r"[^\w\s一-鿿]+", "", s)
    return s


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _semantic_profile(value: Any):
    """Ignore activity counters/timestamps; retain values, status and provenance."""
    if isinstance(value, dict):
        ignored = {"statistics", "created_at", "updated_at", "last_activity", "last_accessed",
                   "confirmed_at", "observed_at", "access_count"}
        return {str(key): _semantic_profile(item) for key, item in value.items()
                if key not in ignored and not str(key).startswith("_cache")}
    if isinstance(value, (list, tuple)):
        return [_semantic_profile(item) for item in value]
    return value


def build_context_fingerprint(*, history=None, task_state=None, model=None,
                              conversation_id=None, working_memory=None, rag_context=None) -> str:
    """Hash complete context separately from ordinary query normalization.

    This function does not log or persist raw context. Never pass credentials as
    model metadata; ``model_cache_identity`` returns only safe configuration.
    """
    from agent.context_compactor import normalize_history
    state = task_state if isinstance(task_state, dict) else {}
    task = {key: state.get(key) for key in (
        "task_id", "task_version", "active_domain", "expected_slot", "energy_intake",
        "suspended_energy_intake", "energy_intake_suspended", "intake_paused", "last_requests", "pending_tasks",
        "report_context", "last_decision", "task_envelopes") if key in state}
    payload = {"history": normalize_history(history), "task": task, "model": model,
               "conversation_id": conversation_id, "working_memory": working_memory,
               "rag_context": rag_context}
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


def model_cache_identity(user_id: Optional[str] = None) -> dict:
    """Read safe active model metadata and key version without decrypting a key."""
    import os
    result = {"mock_mode": os.getenv("LLM_MOCK", "auto"),
              "temperature": os.getenv("LLM_TEMPERATURE", "0.7")}
    if not user_id:
        return {**result, "provider": os.getenv("API_PROVIDER", os.getenv("LLM_PROVIDER", "openai")),
                "model": os.getenv("API_MODEL", os.getenv("LLM_MODEL", "gpt-4o-mini"))}
    try:
        from paths import ACCOUNTS_DB
        if not Path(ACCOUNTS_DB).exists():
            return {**result, "configured": False}
        with closing(sqlite3.connect(Path(ACCOUNTS_DB).resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
            row = conn.execute("SELECT provider,model,updated_at FROM user_llm_keys WHERE user_id=?",
                               (str(user_id),)).fetchone()
        if not row:
            return {**result, "configured": False}
        from llm.user_keys import PROVIDER_DEFAULT_MODELS
        return {**result, "configured": True, "provider": row[0],
                "model": row[1] or PROVIDER_DEFAULT_MODELS.get(row[0]), "key_version": row[2]}
    except (OSError, sqlite3.Error):
        return {**result, "configured": False, "metadata_unavailable": True}


def build_cache_profile(profile: Dict[str, Any], *, history=None, task_state=None,
                        model=None, conversation_id=None, wiki_fingerprint="",
                        working_memory=None, rag_context=None) -> dict:
    return {**(profile or {}), "_wiki_fingerprint": wiki_fingerprint,
            "_context_fingerprint": build_context_fingerprint(history=history, task_state=task_state,
                model=model, conversation_id=conversation_id, working_memory=working_memory,
                rag_context=rag_context)}


def _profile_fingerprint(user_profile: Dict[str, Any]) -> str:
    """Complete semantic profile and explicit context/Wiki fingerprints."""
    return hashlib.sha256(_canonical(_semantic_profile(user_profile or {})).encode("utf-8")).hexdigest()


def _make_cache_key(query: str, user_id: str, user_profile: Dict[str, Any]) -> str:
    """Versioned full-content key; old cache entries expire through their TTL."""
    nq = _normalize_query(query)
    fp = _profile_fingerprint(user_profile)
    raw = _canonical({"version": 3, "user_id": user_id, "query": nq, "profile": fp})
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# ========== SQLite-backed 缓存 ==========


class QueryCache:
    """
    LLM 响应缓存
    - key: SHA1(用户 + 标准化 query + 画像指纹)
    - value: {message, suggestions} JSON
    - TTL: 1h(默认)
    - invalidation: invalidate(user_id) 清该用户全部
    """

    DEFAULT_TTL = 3600.0  # 1h

    def __init__(self, db_path: Optional[Path] = None, ttl: float = DEFAULT_TTL):
        self.db_path = Path(db_path) if db_path else (DATA_DIR / "query_cache.db")
        self.ttl = ttl
        self._lock = threading.Lock()
        # metrics
        self._hits = 0
        self._misses = 0
        self._sets = 0
        self._invalidations = 0
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self.db_path), timeout=5.0) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS query_cache (
                    cache_key TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_user_id ON query_cache(user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_expires_at ON query_cache(expires_at)")

    def get(
        self, query: str, user_id: str, user_profile: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        读缓存。命中返 {message, suggestions};miss/过期返 None。
        """
        key = _make_cache_key(query, user_id, user_profile)
        now = time.time()
        try:
            with sqlite3.connect(str(self.db_path), timeout=2.0) as conn:
                row = conn.execute(
                    "SELECT payload, expires_at FROM query_cache WHERE cache_key = ?",
                    (key,),
                ).fetchone()
            if row is None:
                with self._lock:
                    self._misses += 1
                return None
            payload_json, expires_at = row
            if expires_at < now:
                # 过期,惰性删除
                self._delete_key(key)
                with self._lock:
                    self._misses += 1
                return None
            with self._lock:
                self._hits += 1
            return json.loads(payload_json)
        except Exception as e:
            logger.warning("[QueryCache] get 异常: %s", e)
            with self._lock:
                self._misses += 1
            return None

    def set(
        self,
        query: str,
        user_id: str,
        user_profile: Dict[str, Any],
        message: str,
        suggestions: list,
    ) -> bool:
        """
        写缓存。返 True 成功 / False 失败(非致命,不影响主路径)
        """
        key = _make_cache_key(query, user_id, user_profile)
        now = time.time()
        payload = json.dumps(
            {"message": message, "suggestions": suggestions},
            ensure_ascii=False,
        )
        try:
            with sqlite3.connect(str(self.db_path), timeout=2.0) as conn:
                conn.execute(
                    """INSERT OR REPLACE INTO query_cache
                       (cache_key, user_id, payload, created_at, expires_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (key, user_id, payload, now, now + self.ttl),
                )
            with self._lock:
                self._sets += 1
            return True
        except Exception as e:
            logger.warning("[QueryCache] set 异常: %s", e)
            return False

    def invalidate(self, user_id: str) -> int:
        """
        清除某用户所有缓存(画像变更时调)

        返清除条数
        """
        try:
            with sqlite3.connect(str(self.db_path), timeout=2.0) as conn:
                cur = conn.execute("DELETE FROM query_cache WHERE user_id = ?", (user_id,))
                count = cur.rowcount
            with self._lock:
                self._invalidations += count
            logger.info("[QueryCache] invalidate user=%s 清 %d 条", user_id, count)
            return count
        except Exception as e:
            logger.warning("[QueryCache] invalidate 异常: %s", e)
            return 0

    def _delete_key(self, key: str) -> None:
        try:
            with sqlite3.connect(str(self.db_path), timeout=2.0) as conn:
                conn.execute("DELETE FROM query_cache WHERE cache_key = ?", (key,))
        except Exception:
            pass

    def cleanup_expired(self) -> int:
        """清理过期条目(可由 scheduler 周期调)"""
        try:
            with sqlite3.connect(str(self.db_path), timeout=5.0) as conn:
                cur = conn.execute("DELETE FROM query_cache WHERE expires_at < ?", (time.time(),))
                count = cur.rowcount
            return count
        except Exception as e:
            logger.warning("[QueryCache] cleanup 异常: %s", e)
            return 0

    def stats(self) -> Dict[str, Any]:
        """返回 metrics dict(P5-B 接入 /api/metrics)"""
        with self._lock:
            hits = self._hits
            misses = self._misses
            sets = self._sets
            invalidations = self._invalidations
        total = hits + misses
        hit_rate = (hits / total) if total > 0 else 0.0
        # 当前 size(实时查表,慢的话后续可缓存)
        try:
            with sqlite3.connect(str(self.db_path), timeout=2.0) as conn:
                size = conn.execute("SELECT COUNT(*) FROM query_cache").fetchone()[0]
        except Exception:
            size = -1
        return {
            "hits": hits,
            "misses": misses,
            "sets": sets,
            "invalidations": invalidations,
            "hit_rate": hit_rate,
            "size": size,
            "ttl_seconds": self.ttl,
        }

    def reset_metrics(self) -> None:
        """重置 hits/misses/sets/invalidations 计数(测试用)"""
        with self._lock:
            self._hits = 0
            self._misses = 0
            self._sets = 0
            self._invalidations = 0


# ========== 全局单例 ==========

_cache_instance: Optional[QueryCache] = None
_cache_lock = threading.Lock()


def get_query_cache() -> QueryCache:
    """双检锁单例"""
    global _cache_instance
    if _cache_instance is None:
        with _cache_lock:
            if _cache_instance is None:
                _cache_instance = QueryCache()
    return _cache_instance


def reset_query_cache() -> None:
    """重置(测试用)"""
    global _cache_instance
    with _cache_lock:
        _cache_instance = None
