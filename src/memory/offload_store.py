"""Large-Content External Offloading Store (Codex-Inspired Context Explosion Guard).

Prevents oversized tool outputs, raw RAG articles, map JSON payloads, or HTML reports
from flooding the active LLM context window. Any payload exceeding `threshold_chars`
is persisted in an account-scoped SQLite WAL artifact store and replaced in-context
by a compact deterministic handle that supports bounded on-demand slice retrieval.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple

import paths

DEFAULT_OFFLOAD_THRESHOLD_CHARS = 1200
MAX_ARTIFACT_BYTES = 2 * 1024 * 1024  # 2 MiB
ARTIFACT_TTL_DAYS = 7


@dataclass(frozen=True)
class OffloadPointer:
    artifact_id: str
    label: str
    byte_size: int
    char_count: int
    summary: str
    offloaded: bool

    def render_handle(self) -> str:
        return (
            f"[外挂大内容 artifact={self.artifact_id} | {self.byte_size}B/{self.char_count}字"
            f" | {self.label}] 摘要：{self.summary}"
            f"（完整内容已外挂存储，可按需调用 read_offload('{self.artifact_id}', offset, limit) 分页读取）"
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _compact_summary(text: str, max_chars: int = 240) -> str:
    clean = " ".join((text or "").split())
    if len(clean) <= max_chars:
        return clean
    head = clean[: max_chars - 60]
    tail = clean[-52:]
    return f"{head} … {tail}"


class ContextOffloadStore:
    """Account-scoped SQLite WAL store for externalized large context payloads."""

    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else (paths.DATA_DIR / "offload_artifacts.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS offloaded_artifacts (
                    artifact_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    content TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    byte_size INTEGER NOT NULL,
                    char_count INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )"""
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_offload_user_created "
                "ON offloaded_artifacts(user_id, created_at DESC)"
            )

    def put(
        self,
        *,
        user_id: str,
        label: str,
        payload: Any,
        run_id: str = "",
        summary_chars: int = 240,
    ) -> OffloadPointer:
        if isinstance(payload, str):
            text = payload
        else:
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        raw_bytes = text.encode("utf-8", errors="replace")
        if len(raw_bytes) > MAX_ARTIFACT_BYTES:
            text = raw_bytes[:MAX_ARTIFACT_BYTES].decode("utf-8", errors="ignore")
            raw_bytes = text.encode("utf-8")

        digest = hashlib.sha256(f"{user_id}:{label}:{text}".encode("utf-8")).hexdigest()[:16]
        artifact_id = f"art_{digest}"
        summary = _compact_summary(text, max_chars=summary_chars)
        now = datetime.now(timezone.utc)
        expires = now + timedelta(days=ARTIFACT_TTL_DAYS)
        with self._lock, self._connect() as conn:
            conn.execute(
                """INSERT INTO offloaded_artifacts
                   (artifact_id, user_id, run_id, label, content, summary, byte_size, char_count, created_at, expires_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(artifact_id) DO UPDATE SET
                     run_id=excluded.run_id,
                     expires_at=excluded.expires_at""",
                (
                    artifact_id,
                    str(user_id or "anonymous"),
                    str(run_id or ""),
                    str(label or "payload")[:120],
                    text,
                    summary,
                    len(raw_bytes),
                    len(text),
                    now.isoformat(),
                    expires.isoformat(),
                ),
            )
        return OffloadPointer(
            artifact_id=artifact_id,
            label=str(label or "payload")[:120],
            byte_size=len(raw_bytes),
            char_count=len(text),
            summary=summary,
            offloaded=True,
        )

    def maybe_offload(
        self,
        *,
        user_id: str,
        label: str,
        payload: Any,
        run_id: str = "",
        threshold_chars: int = DEFAULT_OFFLOAD_THRESHOLD_CHARS,
    ) -> Tuple[str, Optional[OffloadPointer]]:
        """Keep small payloads inline; offload oversized payloads and return compact handle."""
        text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if len(text) <= max(200, int(threshold_chars)):
            return text, None
        ptr = self.put(user_id=user_id, label=label, payload=text, run_id=run_id)
        return ptr.render_handle(), ptr

    def read_slice(
        self,
        *,
        user_id: str,
        artifact_id: str,
        offset: int = 0,
        limit: int = 1200,
    ) -> Dict[str, Any]:
        """Account-isolated paged slice read of an externalized artifact."""
        offset = max(0, int(offset))
        limit = max(100, min(int(limit), 8000))
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT artifact_id, user_id, label, content, byte_size, char_count, created_at "
                "FROM offloaded_artifacts WHERE artifact_id = ?",
                (str(artifact_id),),
            ).fetchone()
        if row is None:
            return {"ok": False, "error": "artifact_not_found", "artifact_id": artifact_id}
        if str(row["user_id"]) != str(user_id or "anonymous"):
            return {"ok": False, "error": "forbidden_cross_account", "artifact_id": artifact_id}
        content = row["content"]
        chunk = content[offset: offset + limit]
        return {
            "ok": True,
            "artifact_id": row["artifact_id"],
            "label": row["label"],
            "offset": offset,
            "limit": limit,
            "returned_chars": len(chunk),
            "total_chars": row["char_count"],
            "has_more": (offset + len(chunk)) < row["char_count"],
            "content": chunk,
        }

    def list_recent(self, user_id: str, *, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock, self._connect() as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT artifact_id, run_id, label, summary, byte_size, char_count, created_at "
                "FROM offloaded_artifacts WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                (str(user_id or "anonymous"), max(1, min(int(limit), 50))),
            ).fetchall()
        return [dict(r) for r in rows]

    def prune_expired(self) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM offloaded_artifacts WHERE expires_at < ?", (now,))
            return cur.rowcount


_DEFAULT_OFFLOAD: Optional[ContextOffloadStore] = None


def get_offload_store() -> ContextOffloadStore:
    global _DEFAULT_OFFLOAD
    if _DEFAULT_OFFLOAD is None:
        _DEFAULT_OFFLOAD = ContextOffloadStore()
    return _DEFAULT_OFFLOAD


__all__ = [
    "DEFAULT_OFFLOAD_THRESHOLD_CHARS",
    "OffloadPointer",
    "ContextOffloadStore",
    "get_offload_store",
]
