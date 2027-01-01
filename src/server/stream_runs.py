"""
持久化流式运行(Durable Stream Runs)—— 断线能续、续了不重、重了不卡

现状问题(`/api/chat/stream-trace` + `/api/chat/jobs`):
  - SSE 一断,服务端把 cancel_event 置位 → 本轮被中止,没有"续"的概念
  - 轮询的事件只在内存 deque(1024 环),进程重启即丢
  - 轮询恢复时 cursor 从 0 开始 → 事件重放 → 正文重复
  - 前端 `textContent = streamText` 每个 delta 重写整段 → O(n²) 重排,长回答发涩
  - 状态文案由前端自己编("正在思考...")→ 与后端真实进度脱节(伪状态)

本模块提供:
  1. 事件日志(stream_events):单调 seq 的 append-only 落盘 —— 断线后可按 seq 重放
  2. 运行状态(stream_runs):running/done/failed/cancelled/interrupted + 真实 phase
  3. 幂等启动:(user_id, client_run_id) 唯一 —— 重试/重复提交不会二次烧 token
  4. 断线不解绑:客户端断开只停止"推送",运行继续,重连按 after=seq 续传
  5. 续写(interrupted/failed 且有半截正文):基于 partial_text 续写,首段做重叠裁剪
  6. 监控:events/replays/reconnects/first-token 延迟等计数
"""

from __future__ import annotations

import json
import logging
import os
import queue
import secrets
import sqlite3
import threading
import weakref
from contextlib import contextmanager
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from paths import DATA_DIR

_log = logging.getLogger("server.stream_runs")

RUN_DB_PATH = DATA_DIR / "stream_runs.db"

STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
STATUS_INTERRUPTED = "interrupted"
STATUS_QUEUED = "queued"

TERMINAL_STATUSES = (STATUS_DONE, STATUS_FAILED, STATUS_CANCELLED)

# 事件类型
EVENT_STATUS = "status"      # 真实阶段(取代前端的伪状态)
EVENT_STAGE = "stage"        # 结构化阶段事件(intent/retrieval/skills/tool/generate)
EVENT_TOOL_START = "tool_start"
EVENT_TOOL_DONE = "tool_done"
EVENT_CONTEXT_USAGE = "context_usage"  # 真实上下文 Token 占用
EVENT_DELTA = "delta"        # 正文增量
EVENT_TRACE = "trace"        # 执行步骤明细
EVENT_RESULT = "result"      # 最终结果
EVENT_ERROR = "error"        # 失败
EVENT_HEARTBEAT = "heartbeat"
EVENT_ITEM = "item"
EVENT_PLAN = "plan"
EVENT_APPROVAL = "approval"
EVENT_ARTIFACT = "artifact"

# 真实阶段 → 前端展示文案(后端给,前端不自己编)
PHASE_LABELS = {
    "start": "准备中",
    "memory": "读取记忆",
    "profile": "读取/更新画像",
    "intent": "理解意图",
    "rag": "检索知识库",
    "live_search": "联网检索",
    "tool": "调用工具",
    "travel_planning": "规划出行路线",
    "energy_planning": "生成节能方案",
    "recommendations": "生成个性化推荐",
    "react": "推理与工具选择",
    "llm": "生成回答",
    "plan": "组织回答",
    "done": "完成",
}

_SCHEMA = [
    """
    CREATE TABLE IF NOT EXISTS stream_runs (
        stream_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL,
        client_run_id TEXT NOT NULL,
        parent_stream_id TEXT,
        status TEXT NOT NULL,
        phase TEXT NOT NULL DEFAULT '',
        conversation_id TEXT NOT NULL DEFAULT '',
        request_json TEXT NOT NULL DEFAULT '{}',
        partial_text TEXT NOT NULL DEFAULT '',
        result_json TEXT,
        error_json TEXT,
        attempt INTEGER NOT NULL DEFAULT 1,
        created_at REAL NOT NULL,
        updated_at REAL NOT NULL,
        finished_at REAL,
        UNIQUE(user_id, client_run_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stream_events (
        stream_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        ts REAL NOT NULL,
        type TEXT NOT NULL,
        data TEXT NOT NULL DEFAULT '{}',
        PRIMARY KEY (stream_id, seq)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_stream_events_stream ON stream_events(stream_id, seq)",
    """
    CREATE TABLE IF NOT EXISTS stream_metrics (
        key TEXT PRIMARY KEY,
        value REAL NOT NULL DEFAULT 0
    )
    """,
]


@dataclass
class StreamEvent:
    seq: int
    ts: float
    type: str
    data: Dict[str, Any]


class _StreamCancellation(threading.Event):
    """Serialize the last cooperative stop with the start of the final durable save."""

    def __init__(self):
        super().__init__()
        self._gate = threading.Lock()
        self._committing = False

    def request_stop(self):
        with self._gate:
            if self._committing:
                return False
            self.set()
            return True

    def begin_commit(self):
        with self._gate:
            if self.is_set():
                return False
            self._committing = True
            return True


class StreamRunStore:
    """运行状态 + 事件日志的持久化层(SQLite WAL)。"""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or RUN_DB_PATH)
        self._lock = threading.RLock()
        self._control = None
        self._control_identity = None
        self._control_finalizer = None
        self._event_worker = threading.local()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._init_schema()

    # ---------- 中止信号 ----------

    def cancel_event(self, stream_id: str) -> threading.Event:
        with self._lock:
            event = self._cancel_events.get(stream_id)
            if event is None:
                event = _StreamCancellation()
                self._cancel_events[stream_id] = event
            return event

    def request_cancel(self, stream_id: str) -> bool:
        """请求中止(合作式:worker 真正退出后才算结束)。"""
        with self._lock:
            event = self._cancel_events.get(stream_id)
            if event is None:
                return False
            with self._control_db() as conn:
                row = conn.execute("SELECT status FROM stream_runs WHERE stream_id=?", (stream_id,)).fetchone()
            if row and row["status"] not in (STATUS_QUEUED, STATUS_RUNNING):
                return False
            return event.request_stop()

    def release_cancel_event(self, stream_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(stream_id, None)

    # ---------- 连接 ----------

    def _connect(self, *, serialized=False) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10, check_same_thread=not serialized)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    def close(self):
        """Drop the store's idle connection. A later operation may reopen it."""
        with self._lock:
            if self._control_finalizer is not None:
                self._control_finalizer()
            self._control_finalizer = self._control_identity = self._control = None

    @contextmanager
    def _control_db(self):
        """One connection per store for short, serialized control operations.

        The lock covers every statement, fetch and commit. No cursor escapes
        the lock. Event writers continue to belong to their individual workers.
        """
        with self._lock:
            stat = self.db_path.stat()
            identity = (os.getpid(), stat.st_dev, stat.st_ino)
            if self._control_identity != identity:
                self.close()
                conn = self._connect(serialized=True)
                self._control = conn
                self._control_finalizer = weakref.finalize(self, conn.close)
                self._control_identity = identity
            conn = self._control
            try:
                yield conn
            finally:
                # Never let a failed update bleed into a different request.
                try:
                    if conn.in_transaction:
                        conn.rollback()
                except sqlite3.Error:
                    self.close()
                    raise

    @contextmanager
    def event_writer(self):
        """Reuse only the event connection for the lifetime of one worker turn."""
        if getattr(self._event_worker, 'connection', None) is not None:
            raise RuntimeError('nested event writer')
        conn = self._connect()
        self._event_worker.connection = conn
        try:
            yield
        finally:
            del self._event_worker.connection
            conn.close()

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                for sql in _SCHEMA:
                    conn.execute(sql)
                conn.commit()
            finally:
                conn.close()

    # ---------- 运行 ----------

    def start_run(
        self,
        user_id: str,
        client_run_id: str,
        request: Dict[str, Any],
        parent_stream_id: Optional[str] = None,
    ) -> Tuple[str, bool]:
        """幂等启动。

        Returns:
            (stream_id, created) —— created=False 表示这是同 client_run_id 的重复请求,
            直接复用已有运行(不重复执行、不重复烧 token)。
        """
        now = time.time()
        with self._control_db() as conn:
            # The Python lock covers this store only. Serialize the read/insert
            # pair as well when a second store opens the same WAL database.
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT stream_id, status FROM stream_runs WHERE user_id = ? AND client_run_id = ?",
                (user_id, client_run_id),
            ).fetchone()
            if row is not None:
                return row["stream_id"], False
            stream_id = "sr_" + secrets.token_urlsafe(18)
            attempt = 1
            if parent_stream_id:
                prev = conn.execute(
                    "SELECT attempt FROM stream_runs WHERE stream_id = ? AND user_id = ?",
                    (parent_stream_id, user_id),
                ).fetchone()
                if not prev:
                    raise ValueError("unowned parent stream")
                attempt = prev["attempt"] + 1
            conn.execute(
                """
                INSERT INTO stream_runs
                    (stream_id, user_id, client_run_id, parent_stream_id, status, phase,
                     conversation_id, request_json, partial_text, attempt, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, '', ?, ?, '', ?, ?, ?)
                """,
                (
                    stream_id,
                    user_id,
                    client_run_id,
                    parent_stream_id,
                    STATUS_QUEUED,
                    request.get("conversation_id") or "",
                    json.dumps(request, ensure_ascii=False, default=str),
                    attempt,
                    now,
                    now,
                ),
            )
            conn.commit()
            return stream_id, True

    def find_stream_id(self, user_id: str, client_run_id: str) -> Optional[str]:
        with self._control_db() as conn:
            row = conn.execute(
                "SELECT stream_id FROM stream_runs WHERE user_id = ? AND client_run_id = ?",
                (user_id, client_run_id),
            ).fetchone()
        return row["stream_id"] if row else None

    def snapshot(self, stream_id: str, user_id: str) -> Optional[Dict[str, Any]]:
        # Read the cursor and the text from the same SQLite snapshot.
        with self._control_db() as conn:
            row = conn.execute(
                "SELECT r.*, (SELECT MAX(seq) FROM stream_events WHERE stream_id=r.stream_id) AS cursor "
                "FROM stream_runs r WHERE r.stream_id=? AND r.user_id=?", (stream_id, user_id)
            ).fetchone()
        if row is None:
            return None
        return dict(self._row_to_dict(row), cursor=row["cursor"] or 0)

    def get_run(self, stream_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._control_db() as conn:
            row = conn.execute(
                "SELECT * FROM stream_runs WHERE stream_id = ?", (stream_id,)
            ).fetchone()
        if row is None:
            return None
        if user_id is not None and row["user_id"] != user_id:
            return None
        return self._row_to_dict(row)

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        def _json(value, default):
            if not value:
                return default
            try:
                return json.loads(value)
            except (TypeError, ValueError):
                return default

        return {
            "stream_id": row["stream_id"],
            "user_id": row["user_id"],
            "client_run_id": row["client_run_id"],
            "parent_stream_id": row["parent_stream_id"],
            "status": row["status"],
            "phase": row["phase"],
            "conversation_id": row["conversation_id"],
            "request": _json(row["request_json"], {}),
            "partial_text": row["partial_text"],
            "result": _json(row["result_json"], None),
            "error": _json(row["error_json"], None),
            "attempt": row["attempt"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "finished_at": row["finished_at"],
        }

    def claim_run(self, stream_id: str, user_id: str) -> bool:
        """Only one worker can start a queued turn, including across connections."""
        with self._control_db() as conn:
            changed = conn.execute(
                "UPDATE stream_runs SET status=?, updated_at=? "
                "WHERE stream_id=? AND user_id=? AND status=?",
                (STATUS_RUNNING, time.time(), stream_id, user_id, STATUS_QUEUED),
            )
            conn.commit()
            return changed.rowcount == 1

    def update_run(self, stream_id: str, **fields: Any) -> None:
        allowed = {"status", "phase", "conversation_id", "partial_text", "result_json",
                   "error_json", "finished_at"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates or updates.get("status") == STATUS_QUEUED:
            return
        if "status" in updates and updates["status"] not in (STATUS_RUNNING, *TERMINAL_STATUSES, STATUS_INTERRUPTED):
            raise ValueError("unknown stream status")
        assignments = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [time.time(), stream_id]
        with self._control_db() as conn:
            conn.execute(
                f"UPDATE stream_runs SET {assignments}, updated_at = ? WHERE stream_id = ? AND status IN (?, ?)",
                [*values, STATUS_QUEUED, STATUS_RUNNING],
            )
            conn.commit()

    def append_partial(self, stream_id: str, text: str) -> None:
        """累积半截正文(续写时用作前缀)。"""
        if not text:
            return
        with self._control_db() as conn:
            conn.execute(
                "UPDATE stream_runs SET partial_text = partial_text || ?, updated_at = ? "
                "WHERE stream_id = ? AND status IN (?, ?)",
                (text, time.time(), stream_id, STATUS_QUEUED, STATUS_RUNNING),
            )
            conn.commit()

    def remove_run(self, stream_id: str) -> bool:
        """删除一次运行及其事件(准入被拒时回滚,不留空壳)。"""
        with self._control_db() as conn:
            cursor = conn.execute("DELETE FROM stream_runs WHERE stream_id = ? AND status = ?",
                                  (stream_id, STATUS_QUEUED))
            if cursor.rowcount:
                conn.execute("DELETE FROM stream_events WHERE stream_id = ?", (stream_id,))
            conn.commit()
            return cursor.rowcount > 0

    def finish_run(
        self,
        stream_id: str,
        status: str,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[Dict[str, Any]] = None,
        *,
        emit_terminal: bool = False,
        queued_only: bool = False,
    ) -> bool:
        """Only the first finisher may seal a run and publish its matching terminal event."""
        if status not in (*TERMINAL_STATUSES, STATUS_INTERRUPTED):
            raise ValueError("invalid terminal status")
        now = time.time()
        event = None
        with self._control_db() as conn:
            if emit_terminal:
                # A poller must never observe the terminal status without the
                # corresponding last event. Roll both back if this worker lost.
                conn.execute("BEGIN IMMEDIATE")
                data = result if status == STATUS_DONE else error
                kind = EVENT_RESULT if status == STATUS_DONE else EVENT_ERROR
                seq = conn.execute(
                    "SELECT COALESCE(MAX(seq),0)+1 FROM stream_events WHERE stream_id=?", (stream_id,)
                ).fetchone()[0]
                event = StreamEvent(seq=seq, ts=now, type=kind, data=data or {})
                conn.execute("INSERT INTO stream_events (stream_id, seq, ts, type, data) VALUES (?, ?, ?, ?, ?)",
                             (stream_id, seq, now, kind, json.dumps(event.data, ensure_ascii=False, default=str)))
            changed = conn.execute(
                """
                UPDATE stream_runs
                   SET status = ?, result_json = ?, error_json = ?, finished_at = ?, updated_at = ?
                 WHERE stream_id = ? AND status IN (?, ?)
                """,
                (
                    status,
                    json.dumps(result, ensure_ascii=False, default=str) if result is not None else None,
                    json.dumps(error, ensure_ascii=False, default=str) if error is not None else None,
                    now,
                    now,
                    stream_id, STATUS_QUEUED, STATUS_QUEUED if queued_only else STATUS_RUNNING,
                ),
            )
            if changed.rowcount != 1:
                conn.rollback()
                return False
            conn.commit()
            # Publish terminal status and release this reservation before
            # another poll can observe the terminal row under the lock.
            reservation = getattr(self._event_worker, 'reservation', None)
            if status in TERMINAL_STATUSES and reservation and reservation[0] == stream_id:
                reservation[1]()
                self._event_worker.reservation = None
        if event is not None:
            get_hub().publish(stream_id, event)
        return True

    # ---------- 事件 ----------

    def append_event(self, stream_id: str, event_type: str, data: Dict[str, Any]) -> int:
        """追加一条事件,返回分配的 seq(单调递增,per stream)。

        序号在事务里分配(BEGIN IMMEDIATE + MAX(seq)+1),保证并发写下也不重号。
        """
        return self._append_event(stream_id, event_type, data)

    def append_delta(self, stream_id: str, text: str) -> int:
        """Commit a delta and its recovery snapshot before publishing either."""
        if not isinstance(text, str) or not text:
            raise ValueError('delta must be nonempty text')
        return self._append_event(stream_id, EVENT_DELTA, {'text': text}, partial=text)

    def _append_event(self, stream_id, event_type, data, partial=None):
        now = time.time()
        payload = json.dumps(data, ensure_ascii=False, default=str)
        with self._lock:
            writer = getattr(self._event_worker, 'connection', None)
            conn = writer or self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) AS m, (SELECT status FROM stream_runs WHERE stream_id=?) AS state "
                    "FROM stream_events WHERE stream_id = ?", (stream_id, stream_id),
                ).fetchone()
                if row["state"] in (*TERMINAL_STATUSES, STATUS_INTERRUPTED):
                    if partial is not None:
                        raise ValueError('delta requires a running stream')
                    conn.rollback()
                    return 0
                seq = int(row["m"] or 0) + 1
                conn.execute(
                    "INSERT INTO stream_events (stream_id, seq, ts, type, data) VALUES (?, ?, ?, ?, ?)",
                    (stream_id, seq, now, event_type, payload),
                )
                if event_type == EVENT_STATUS and isinstance(data.get('phase'), str):
                    conn.execute('UPDATE stream_runs SET phase=?, updated_at=? WHERE stream_id=? AND status IN (?,?)',
                                 (data['phase'], now, stream_id, STATUS_QUEUED, STATUS_RUNNING))
                if partial is not None:
                    changed = conn.execute(
                        "UPDATE stream_runs SET partial_text = partial_text || ?, updated_at = ? "
                        "WHERE stream_id = ? AND status = ?",
                        (partial, now, stream_id, STATUS_RUNNING),
                    )
                    if changed.rowcount != 1:
                        raise ValueError('delta requires a running stream')
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                if writer is None:
                    conn.close()
        event = StreamEvent(seq=seq, ts=now, type=event_type, data=data)
        get_hub().publish(stream_id, event)
        return seq

    def events_since(self, stream_id: str, after: int = 0, limit: int = 2000) -> List[Dict[str, Any]]:
        with self._control_db() as conn:
            rows = conn.execute(
                "SELECT seq, ts, type, data FROM stream_events "
                "WHERE stream_id = ? AND seq > ? ORDER BY seq ASC LIMIT ?",
                (stream_id, after, limit),
            ).fetchall()
        events: List[Dict[str, Any]] = []
        for row in rows:
            try:
                data = json.loads(row["data"] or "{}")
            except (TypeError, ValueError):
                data = {}
            events.append({"seq": row["seq"], "ts": row["ts"], "type": row["type"], "data": data})
        return events

    def last_seq(self, stream_id: str) -> int:
        with self._control_db() as conn:
            row = conn.execute(
                "SELECT MAX(seq) AS m FROM stream_events WHERE stream_id = ?", (stream_id,)
            ).fetchone()
        return int(row["m"] or 0) if row else 0

    def trim_events(self, stream_id: str, keep_last: int = 4000) -> None:
        """事件日志裁剪(只保留尾部,避免长会话无限膨胀)。"""
        with self._control_db() as conn:
            conn.execute(
                """
                DELETE FROM stream_events
                 WHERE stream_id = ?
                   AND seq < (
                        SELECT COALESCE(MIN(seq), 0) FROM (
                            SELECT seq FROM stream_events WHERE stream_id = ? ORDER BY seq DESC LIMIT ?
                        )
                   )
                   AND (SELECT COUNT(*) FROM stream_events WHERE stream_id = ?) > ?
                """,
                (stream_id, stream_id, keep_last, stream_id, keep_last),
            )
            conn.commit()

    # ---------- 监控 ----------

    def bump(self, key: str, amount: float = 1.0) -> None:
        with self._control_db() as conn:
            conn.execute(
                "INSERT INTO stream_metrics (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = value + excluded.value",
                (key, amount),
            )
            conn.commit()

    def metrics(self) -> Dict[str, float]:
        with self._control_db() as conn:
            rows = conn.execute("SELECT key, value FROM stream_metrics").fetchall()
        return {row["key"]: float(row["value"]) for row in rows}

    def stats(self) -> Dict[str, Any]:
        """流式运行的监控面板数据。"""
        with self._control_db() as conn:
            status_rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM stream_runs GROUP BY status"
            ).fetchall()
            totals = conn.execute(
                """
                SELECT COUNT(*) AS total,
                       AVG(CASE WHEN finished_at IS NOT NULL
                                THEN finished_at - created_at END) AS avg_ms
                  FROM stream_runs
                """
            ).fetchone()
            events = conn.execute("SELECT COUNT(*) AS n FROM stream_events").fetchone()
            active = conn.execute(
                "SELECT COUNT(*) AS n FROM stream_runs WHERE status IN (?, ?)",
                (STATUS_RUNNING, STATUS_QUEUED),
            ).fetchone()
        by_status = {row["status"]: int(row["n"]) for row in status_rows}
        metrics = self.metrics()
        total = int(totals["total"] or 0)
        completed = by_status.get(STATUS_DONE, 0)
        failed = by_status.get(STATUS_FAILED, 0)
        return {
            "total_runs": total,
            "active_runs": int(active["n"] or 0),
            "by_status": by_status,
            "completed": completed,
            "failed": failed,
            "cancelled": by_status.get(STATUS_CANCELLED, 0),
            "interrupted": by_status.get(STATUS_INTERRUPTED, 0),
            "completion_rate": round(completed / total, 4) if total else 0.0,
            "error_rate": round(failed / total, 4) if total else 0.0,
            "events_total": int(events["n"] or 0),
            "avg_duration_ms": round(float(totals["avg_ms"] or 0) * 1000, 1),
            "first_delta_avg_ms": round(metrics.get("first_delta_ms_sum", 0), 1),
            "reconnects": int(metrics.get("reconnects", 0)),
            "replayed_events": int(metrics.get("replayed_events", 0)),
            "duplicate_events_suppressed": int(metrics.get("duplicate_events_suppressed", 0)),
            "continuations": int(metrics.get("continuations", 0)),
            "retries": int(metrics.get("retries", 0)),
        }


class StreamHub:
    """进程内实时分发(事件先落盘再推送 → 重放永远是权威来源)。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subscribers: Dict[str, List[queue.Queue]] = {}

    def subscribe(self, stream_id: str) -> queue.Queue:
        channel: queue.Queue = queue.Queue(maxsize=512)
        with self._lock:
            self._subscribers.setdefault(stream_id, []).append(channel)
        return channel

    def unsubscribe(self, stream_id: str, channel: queue.Queue) -> None:
        with self._lock:
            channels = self._subscribers.get(stream_id)
            if not channels:
                return
            if channel in channels:
                channels.remove(channel)
            if not channels:
                self._subscribers.pop(stream_id, None)

    def publish(self, stream_id: str, event: StreamEvent) -> None:
        with self._lock:
            channels = list(self._subscribers.get(stream_id, []))
        for channel in channels:
            try:
                channel.put_nowait(event)
            except queue.Full:
                # 慢订阅者:丢弃最旧的实时推送(重连时会按 seq 重放,不会丢内容)
                try:
                    channel.get_nowait()
                    channel.put_nowait(event)
                except (queue.Empty, queue.Full):
                    pass


_hub: Optional[StreamHub] = None
_hub_lock = threading.Lock()


def get_hub() -> StreamHub:
    global _hub
    if _hub is None:
        with _hub_lock:
            if _hub is None:
                _hub = StreamHub()
    return _hub


_store: Optional[StreamRunStore] = None
_store_lock = threading.Lock()


def get_stream_store() -> StreamRunStore:
    global _store
    if _store is None:
        with _store_lock:
            if _store is None:
                _store = StreamRunStore()
    return _store


# ================= 运行执行 =================


class StreamRunCancelled(Exception):
    """用户中止本轮。"""


def phase_label(step: str, label: str = "") -> str:
    """把 trace 步骤映射成真实阶段文案(前端直接用,不再自己编)。"""
    if step in PHASE_LABELS:
        return PHASE_LABELS[step]
    return label or step or "处理中"


def trim_overlap(prefix: str, incoming: str) -> str:
    """Only an exact suffix repeated at the start is an echo. Never cut a shared heading."""
    if not prefix or not incoming:
        return incoming
    for size in range(min(4000, len(prefix), len(incoming)), 7, -1):
        if prefix.endswith(incoming[:size]):
            return incoming[size:]
    return incoming


class _ContinuationStart:
    """Wait across chunk boundaries only while a longer suffix could still match."""

    def __init__(self, prefix):
        self.prefix = prefix[-4000:] if len(prefix) >= 8 else ''
        self.pending = ''

    def feed(self, text, *, final=False):
        if not self.prefix:
            return text
        combined = self.pending + text
        if not final and len(combined) < len(self.prefix):
            # Any potential match must begin at least eight characters from the end.
            last_start = len(self.prefix) - max(8, len(combined) + 1)
            if last_start >= 0 and self.prefix.find(combined, 0, last_start + len(combined)) >= 0:
                self.pending = combined
                return ''
        result = trim_overlap(self.prefix, combined)
        self.prefix = self.pending = ''
        return result


from contextvars import ContextVar

_continuation = ContextVar("run_continuation", default=None)


def continuation_history(user_id, conversation_id):
    """The interrupted answer is assistant context, never a user-supplied fact."""
    state = _continuation.get()
    if not state or state[:2] != (user_id, conversation_id):
        return []
    return [{"role": "user", "content": state[2]}, {"role": "assistant", "content": state[3]}]


def execute_run(
    stream_id: str,
    user_id: str,
    request: Dict[str, Any],
    agent,
    cancel_event: threading.Event,
    store: Optional[StreamRunStore] = None,
) -> None:
    """在后台线程里跑一轮,并把过程写成可重放的事件。

    关键点:客户端断开不影响本轮 —— 事件落盘,重连按 seq 续传。
    """
    store = store or get_stream_store()
    from agent.trace import JobCancelled, Trace

    message = request.get("message", "")
    conversation_id = request.get("conversation_id")
    continuation_prefix = (request.get("continuation_prefix") or "")[-4000:]
    start_buffer = _ContinuationStart(continuation_prefix)
    start_new = bool(request.get("start_new"))

    def _stage_kind(step_name: str) -> str:
        s = str(step_name or "").lower()
        if s in ("intent", "start"):
            return "intent"
        if s in ("memory", "profile", "rag", "live_search"):
            return "retrieval"
        if "skill" in s:
            return "skills"
        if s in ("tool", "travel_planning", "energy_planning"):
            return "tool"
        if s in ("llm", "react", "plan"):
            return "generate"
        return s or "stage"

    def _emit_context_usage(extra_text: str = "") -> None:
        try:
            from agent.context_budget import estimate_request_tokens
            max_tokens = 32768
            msgs = [{"role": "user", "content": str(message or "")}]
            if extra_text:
                msgs.append({"role": "assistant", "content": str(extra_text)})
            est = estimate_request_tokens(msgs)
            used = int(est.get("total_tokens") or 0) + 1200
            pct = min(100, max(1, round((used / max_tokens) * 100)))
            store.append_event(stream_id, EVENT_CONTEXT_USAGE, {
                "used_tokens": used,
                "max_tokens": max_tokens,
                "percent": pct,
                "used_k": round(used / 1000.0, 1),
                "max_k": round(max_tokens / 1000.0, 1),
                "source": "context_budget",
            })
        except Exception:
            pass

    def emit_status(step: str, label: str, status: str = "running", extra: Optional[Dict] = None) -> None:
        payload = {
            "phase": phase_label(step, label),
            "step": step,
            "label": label,
            "status": status,
        }
        if extra:
            payload.update(extra)
        store.append_event(stream_id, EVENT_STATUS, payload)
        store.append_event(stream_id, EVENT_STAGE, {
            "stage": _stage_kind(step),
            "step": step,
            "label": payload["phase"],
            "status": status,
        })

    def bind_conversation():
        # GreenAgent allocates a new id before its first trace step. Save it
        # before any partial text so a cancelled first turn can be continued.
        nonlocal conversation_id
        if not conversation_id:
            from agent.run_context import current_run
            ctx = current_run()
            if ctx and ctx.conversation_id and ctx.user_id == user_id:
                conversation_id = ctx.conversation_id
                store.update_run(stream_id, conversation_id=conversation_id)

    def on_step(entry: Dict[str, Any]) -> None:
        bind_conversation()
        if cancel_event.is_set():
            raise JobCancelled()
        step = entry.get("step", "")
        label = entry.get("label", "")
        status = entry.get("status", "done")
        # 真实阶段落到运行状态(前端状态条直接显示,不再自编)
        store.append_event(
            stream_id,
            EVENT_STATUS,
            {
                "phase": phase_label(step, label),
                "step": step,
                "label": label,
                "status": status,
                "id": entry.get("id"),
                "version": 1,
                "step_id": entry.get("step_id", entry.get("id")),
                "parent_id": entry.get("parent_id"),
                "finished_at": entry.get("finished_at"),
                "timing_kind": entry.get("timing_kind"),
                "elapsed_ms": entry.get("elapsed_ms"),
                "duration_ms": entry.get("duration_ms"),
                "ts": entry.get("ts"),
                "detail": entry.get("detail"),
            },
        )
        stage_kind = _stage_kind(step)
        store.append_event(stream_id, EVENT_STAGE, {
            "stage": stage_kind,
            "step": step,
            "label": phase_label(step, label),
            "status": status,
            "elapsed_ms": entry.get("elapsed_ms") or entry.get("duration_ms"),
        })
        if stage_kind == "tool":
            ev_type = EVENT_TOOL_START if status == "running" else EVENT_TOOL_DONE
            store.append_event(stream_id, ev_type, {
                "tool": step,
                "label": label or phase_label(step, label),
                "status": status,
                "elapsed_ms": entry.get("elapsed_ms") or entry.get("duration_ms"),
            })

    def on_delta(piece: str) -> None:
        bind_conversation()
        if cancel_event.is_set():
            raise JobCancelled()
        if not piece:
            return
        text = start_buffer.feed(piece)
        if not text:
            return
        store.append_delta(stream_id, text)
        if not getattr(on_delta, "_first", True):
            return
        on_delta._first = False  # type: ignore[attr-defined]
        started = store.get_run(stream_id) or {}
        created_at = float(started.get("created_at") or time.time())
        store.bump("first_delta_ms_sum", (time.time() - created_at) * 1000)
        store.bump("first_delta_count", 1)

    if not store.claim_run(stream_id, user_id):
        return
    if getattr(store._event_worker, 'reservation', None):
        store._event_worker.claimed = stream_id
    trace = Trace(on_step=on_step)

    def cancelled():
        store.finish_run(stream_id, STATUS_CANCELLED,
                         error={"code": "CANCELLED", "message": "本轮已停止。"}, emit_terminal=True)

    try:
        if cancel_event.is_set():
            raise JobCancelled()
        emit_status("start", "准备本轮处理", "running")
        _emit_context_usage()
        if callable(agent) and not hasattr(agent, 'chat_enhanced'):
            agent = agent()
        if cancel_event.is_set():
            raise JobCancelled()
        extra_kwargs = {}
        if request.get("command_id"):
            extra_kwargs["command_id"] = request["command_id"]
            extra_kwargs["command_fingerprint"] = request.get("command_fingerprint")
        _locale = str(request.get("locale") or request.get("language") or "").strip()
        if _locale:
            extra_kwargs["locale"] = _locale
        if isinstance(request.get("context_sources"), list):
            extra_kwargs["context_sources"] = request["context_sources"]
        location = request.get("location")
        if request.get("location_context") is not None:
            from server.routers.chat import request_location
            location = request_location(request["location_context"], user_id, request)
        turn = None
        if conversation_id and continuation_prefix and request.get("original_message"):
            turn = (user_id, conversation_id, request["original_message"], continuation_prefix[-4000:])
        token = _continuation.set(turn)
        try:
            try:
                response = agent.chat_enhanced(
                    user_id,
                    message,
                    conversation_id,
                    trace=trace,
                    user_location=location or None,
                    start_new=start_new,
                    on_delta=on_delta,
                    cancel_event=cancel_event,
                    plan_action=request.get("plan_action"),
                    **extra_kwargs,
                )
            except TypeError:
                extra_kwargs.pop("locale", None)
                extra_kwargs.pop("context_sources", None)
                response = agent.chat_enhanced(
                    user_id,
                    message,
                    conversation_id,
                    trace=trace,
                    user_location=location or None,
                    start_new=start_new,
                    on_delta=on_delta,
                    cancel_event=cancel_event,
                    plan_action=request.get("plan_action"),
                    **extra_kwargs,
                )
        finally:
            _continuation.reset(token)
            tail = start_buffer.feed("", final=True)
            if tail and not cancel_event.is_set():
                store.append_delta(stream_id, tail)
        info = getattr(response, 'personalization_info', None) or {}
        receipt = info.get('conversation_commit') if isinstance(info, dict) else None
        saved = isinstance(receipt, dict) and receipt.get('saved') is True
        # Blocking providers may return without a final trace or token callback.
        seal = getattr(cancel_event, 'begin_commit', None)
        if not saved and (cancel_event.is_set() or (seal and not seal())):
            raise JobCancelled()
    except (JobCancelled, __import__("asyncio").CancelledError):
        cancelled()
        return
    except Exception as exc:  # noqa: BLE001 —— 兜底成公开错误
        from agent.llm_wait import public_wait_error

        if cancel_event.is_set():
            cancelled()
            return
        public = public_wait_error(exc)
        error = (
            {"code": public["code"], "message": public["message"]}
            if public
            else {"code": "INTERNAL", "message": "本轮回答未能完成,请稍后重试。"}
        )
        if not store.finish_run(stream_id, STATUS_FAILED, error=error, emit_terminal=True):
            return
        _log.warning("[stream-run] %s failed: %s", stream_id, type(exc).__name__)
        return

    from agent.execution_trace_v2 import build_structured_trace
    structured_trace = build_structured_trace(
        intent=getattr(response, "intent", "react"),
        tool_result=getattr(response, "tool_result", None),
        raw_trace=getattr(response, "trace", []),
        personalization=getattr(response, "personalization_info", {}),
    )
    result = {
        "message": trim_overlap(continuation_prefix, getattr(response, "message", "")),
        "conversation_id": getattr(response, "conversation_id", conversation_id),
        "intent": getattr(response, "intent", "react"),
        "suggestions": getattr(response, "suggestions", []),
        "knowledge_refs": getattr(response, "knowledge_refs", []),
        "timestamp": getattr(response, "timestamp", None),
        "recommendations": getattr(response, "recommendations", []),
        "tool_result": getattr(response, "tool_result", None),
        "personalization": getattr(response, "personalization_info", {}),
        "profile_updates": getattr(response, "profile_updates", {}),
        "trace": getattr(response, "trace", []),
        "structured_trace": structured_trace,
    }
    _emit_context_usage(str(result.get("message") or ""))
    store.update_run(stream_id, conversation_id=str(result.get("conversation_id") or ""))
    if not store.finish_run(stream_id, STATUS_DONE, result=result, emit_terminal=True):
        return
    store.bump("completed")
    try:
        store.trim_events(stream_id)
    except Exception:
        pass
    _log.info("[stream-run] %s done (events=%s)", stream_id, store.last_seq(stream_id))


def spawn_run(
    stream_id: str,
    user_id: str,
    request: Dict[str, Any],
    agent,
    store: Optional[StreamRunStore] = None,
) -> threading.Thread:
    """在后台线程里跑一轮(与 HTTP 连接解耦 —— 客户端断开不影响本轮)。

    `agent` 可以是实例,也可以是**取实例的函数**:懒加载的 GreenAgent 首次构造要建
    RAG 引擎(约 30s),放在请求线程里会把首包时间吃光 —— 传函数则由 worker 线程构造。
    """
    store = store or get_stream_store()
    run = store.get_run(stream_id, user_id)
    if not run or run["status"] != STATUS_QUEUED:
        return
    from server.chat_jobs import ChatJobCancelled, get_chat_job_store
    jobs = get_chat_job_store()
    release_capacity = jobs.reserve_stream_turn(user_id)
    cancel_event = store.cancel_event(stream_id)

    def _worker() -> None:
        set_llm_user = None
        store._event_worker.reservation = (stream_id, release_capacity)
        store._event_worker.claimed = None
        try:
            from llm.client import set_llm_user as _set

            set_llm_user = _set
            _set(user_id)
        except Exception:
            pass
        try:
            from contextlib import nullcontext
            try:
                from agent.company.events import emitter as _company_emitter
            except Exception:
                _company_emitter = None
            _company_ctx = (_company_emitter(lambda kind, payload: store.append_event(stream_id, kind, payload))
                            if _company_emitter is not None else nullcontext())
            with jobs.stream_execution_slot(cancel_event), store.event_writer(), _company_ctx:
                execute_run(stream_id, user_id, request, agent, cancel_event, store=store)
        except ChatJobCancelled:
            store.finish_run(stream_id, STATUS_CANCELLED,
                             error={"code": "CANCELLED", "message": "本轮已停止。"},
                             emit_terminal=True, queued_only=store._event_worker.claimed != stream_id)
        except Exception as exc:  # noqa: BLE001
            _log.warning("[stream-run] %s worker 失败: %s", stream_id, type(exc).__name__)
            if store._event_worker.reservation is None:
                return
            try:
                store.finish_run(stream_id, STATUS_FAILED,
                                 error={"code": "INTERNAL", "message": "本轮回答未能完成,请稍后重试。"},
                                 emit_terminal=True, queued_only=store._event_worker.claimed != stream_id)
            except Exception as write_error:
                _log.warning("[stream-run] terminal write failed: %s", type(write_error).__name__)
        finally:
            if set_llm_user is not None:
                try:
                    set_llm_user(None)
                except Exception:
                    pass
            del store._event_worker.reservation
            del store._event_worker.claimed
            store.release_cancel_event(stream_id)
            release_capacity()

    try:
        jobs.submit_stream(_worker)
    except BaseException:
        release_capacity()
        store.release_cancel_event(stream_id)
        raise
    return None


def mark_orphaned_runs_interrupted() -> int:
    """进程重启后,把上一进程遗留的 running 运行标记为 interrupted(可续写)。"""
    store = get_stream_store()
    with store._lock:  # noqa: SLF001 —— 同模块内部使用
        conn = store._connect()
        try:
            cursor = conn.execute(
                "UPDATE stream_runs SET status = ?, updated_at = ? "
                "WHERE status IN (?, ?)",
                (STATUS_INTERRUPTED, time.time(), STATUS_RUNNING, STATUS_QUEUED),
            )
            conn.commit()
            return cursor.rowcount or 0
        finally:
            conn.close()


__all__ = [
    "StreamRunStore",
    "StreamEvent",
    "StreamHub",
    "get_stream_store",
    "get_hub",
    "execute_run",
    "spawn_run",
    "mark_orphaned_runs_interrupted",
    "trim_overlap",
    "phase_label",
    "STATUS_RUNNING",
    "STATUS_DONE",
    "STATUS_FAILED",
    "STATUS_CANCELLED",
    "STATUS_INTERRUPTED",
    "STATUS_QUEUED",
    "EVENT_STATUS",
    "EVENT_DELTA",
    "EVENT_TRACE",
    "EVENT_RESULT",
    "EVENT_ERROR",
    "EVENT_HEARTBEAT",
    "EVENT_ITEM",
    "EVENT_PLAN",
    "EVENT_APPROVAL",
    "EVENT_ARTIFACT",
]
