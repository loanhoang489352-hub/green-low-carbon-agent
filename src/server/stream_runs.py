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
EVENT_DELTA = "delta"        # 正文增量
EVENT_TRACE = "trace"        # 执行步骤明细
EVENT_RESULT = "result"      # 最终结果
EVENT_ERROR = "error"        # 失败
EVENT_HEARTBEAT = "heartbeat"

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


class StreamRunStore:
    """运行状态 + 事件日志的持久化层(SQLite WAL)。"""

    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = Path(db_path or RUN_DB_PATH)
        self._lock = threading.RLock()
        self._cancel_events: Dict[str, threading.Event] = {}
        self._init_schema()

    # ---------- 中止信号 ----------

    def cancel_event(self, stream_id: str) -> threading.Event:
        with self._lock:
            event = self._cancel_events.get(stream_id)
            if event is None:
                event = threading.Event()
                self._cancel_events[stream_id] = event
            return event

    def request_cancel(self, stream_id: str) -> bool:
        """请求中止(合作式:worker 真正退出后才算结束)。"""
        with self._lock:
            event = self._cancel_events.get(stream_id)
            if event is None:
                return False
            event.set()
            return True

    def release_cancel_event(self, stream_id: str) -> None:
        with self._lock:
            self._cancel_events.pop(stream_id, None)

    # ---------- 连接 ----------

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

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
        with self._lock:
            conn = self._connect()
            try:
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
                        "SELECT attempt FROM stream_runs WHERE stream_id = ?", (parent_stream_id,)
                    ).fetchone()
                    attempt = (prev["attempt"] + 1) if prev else 1
                conn.execute(
                    """
                    INSERT INTO stream_runs
                        (stream_id, user_id, client_run_id, parent_stream_id, status, phase,
                         conversation_id, request_json, partial_text, attempt, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, '', '', ?, '', ?, ?, ?)
                    """,
                    (
                        stream_id,
                        user_id,
                        client_run_id,
                        parent_stream_id,
                        STATUS_QUEUED,
                        json.dumps(request, ensure_ascii=False, default=str),
                        attempt,
                        now,
                        now,
                    ),
                )
                conn.commit()
                return stream_id, True
            finally:
                conn.close()

    def get_run(self, stream_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT * FROM stream_runs WHERE stream_id = ?", (stream_id,)
                ).fetchone()
            finally:
                conn.close()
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

    def update_run(self, stream_id: str, **fields: Any) -> None:
        allowed = {"status", "phase", "conversation_id", "partial_text", "result_json",
                   "error_json", "finished_at"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if not updates:
            return
        assignments = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [time.time(), stream_id]
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    f"UPDATE stream_runs SET {assignments}, updated_at = ? WHERE stream_id = ?",
                    values,
                )
                conn.commit()
            finally:
                conn.close()

    def append_partial(self, stream_id: str, text: str) -> None:
        """累积半截正文(续写时用作前缀)。"""
        if not text:
            return
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "UPDATE stream_runs SET partial_text = partial_text || ?, updated_at = ? "
                    "WHERE stream_id = ?",
                    (text, time.time(), stream_id),
                )
                conn.commit()
            finally:
                conn.close()

    def remove_run(self, stream_id: str) -> bool:
        """删除一次运行及其事件(准入被拒时回滚,不留空壳)。"""
        with self._lock:
            conn = self._connect()
            try:
                conn.execute("DELETE FROM stream_events WHERE stream_id = ?", (stream_id,))
                cursor = conn.execute("DELETE FROM stream_runs WHERE stream_id = ?", (stream_id,))
                conn.commit()
                return cursor.rowcount > 0
            finally:
                conn.close()

    def finish_run(
        self,
        stream_id: str,
        status: str,
        result: Optional[Dict[str, Any]] = None,
        error: Optional[Dict[str, Any]] = None,
    ) -> None:
        now = time.time()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    UPDATE stream_runs
                       SET status = ?, result_json = ?, error_json = ?, finished_at = ?, updated_at = ?
                     WHERE stream_id = ?
                    """,
                    (
                        status,
                        json.dumps(result, ensure_ascii=False, default=str) if result is not None else None,
                        json.dumps(error, ensure_ascii=False, default=str) if error is not None else None,
                        now,
                        now,
                        stream_id,
                    ),
                )
                conn.commit()
            finally:
                conn.close()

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
            conn = self._connect()
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) AS m FROM stream_events WHERE stream_id = ?",
                    (stream_id,),
                ).fetchone()
                seq = int(row["m"] or 0) + 1
                conn.execute(
                    "INSERT INTO stream_events (stream_id, seq, ts, type, data) VALUES (?, ?, ?, ?, ?)",
                    (stream_id, seq, now, event_type, payload),
                )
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
                conn.close()
        event = StreamEvent(seq=seq, ts=now, type=event_type, data=data)
        get_hub().publish(stream_id, event)
        return seq

    def events_since(self, stream_id: str, after: int = 0, limit: int = 2000) -> List[Dict[str, Any]]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT seq, ts, type, data FROM stream_events "
                    "WHERE stream_id = ? AND seq > ? ORDER BY seq ASC LIMIT ?",
                    (stream_id, after, limit),
                ).fetchall()
            finally:
                conn.close()
        events: List[Dict[str, Any]] = []
        for row in rows:
            try:
                data = json.loads(row["data"] or "{}")
            except (TypeError, ValueError):
                data = {}
            events.append({"seq": row["seq"], "ts": row["ts"], "type": row["type"], "data": data})
        return events

    def last_seq(self, stream_id: str) -> int:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT MAX(seq) AS m FROM stream_events WHERE stream_id = ?", (stream_id,)
                ).fetchone()
            finally:
                conn.close()
        return int(row["m"] or 0) if row else 0

    def trim_events(self, stream_id: str, keep_last: int = 4000) -> None:
        """事件日志裁剪(只保留尾部,避免长会话无限膨胀)。"""
        with self._lock:
            conn = self._connect()
            try:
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
            finally:
                conn.close()

    # ---------- 监控 ----------

    def bump(self, key: str, amount: float = 1.0) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    "INSERT INTO stream_metrics (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = value + excluded.value",
                    (key, amount),
                )
                conn.commit()
            finally:
                conn.close()

    def metrics(self) -> Dict[str, float]:
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute("SELECT key, value FROM stream_metrics").fetchall()
            finally:
                conn.close()
        return {row["key"]: float(row["value"]) for row in rows}

    def stats(self) -> Dict[str, Any]:
        """流式运行的监控面板数据。"""
        with self._lock:
            conn = self._connect()
            try:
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
            finally:
                conn.close()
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
    """续写时裁掉与已有正文重复的前缀(避免"续了又重")。

    取最长公共前缀长度,若 incoming 以该前缀开头则裁掉;否则按行/句边界找重叠。
    """
    if not prefix or not incoming:
        return incoming
    max_len = min(len(prefix), len(incoming))
    # 二分找最长公共前缀
    low, high = 0, max_len
    while low < high:
        mid = (low + high + 1) // 2
        if incoming[:mid] == prefix[:mid]:
            low = mid
        else:
            high = mid - 1
    common = low
    if common >= 8 and incoming.startswith(prefix[:common]):
        return incoming[common:]
    # 退一步:按最后 200 字符找重叠起点
    tail = prefix[-200:]
    idx = incoming.find(tail[:60]) if len(tail) >= 60 else -1
    if idx > 0:
        return incoming[idx + 60:]
    return incoming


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
    hub = get_hub()

    from agent.trace import JobCancelled, Trace

    message = request.get("message", "")
    conversation_id = request.get("conversation_id")
    continuation_prefix = request.get("continuation_prefix") or ""
    start_new = bool(request.get("start_new"))

    def emit_status(step: str, label: str, status: str = "running", extra: Optional[Dict] = None) -> None:
        store.update_run(stream_id, phase=phase_label(step, label))
        payload = {
            "phase": phase_label(step, label),
            "step": step,
            "label": label,
            "status": status,
        }
        if extra:
            payload.update(extra)
        store.append_event(stream_id, EVENT_STATUS, payload)

    def on_step(entry: Dict[str, Any]) -> None:
        if cancel_event.is_set():
            raise JobCancelled()
        step = entry.get("step", "")
        label = entry.get("label", "")
        status = entry.get("status", "done")
        # 真实阶段落到运行状态(前端状态条直接显示,不再自编)
        store.update_run(stream_id, phase=phase_label(step, label))
        store.append_event(
            stream_id,
            EVENT_STATUS,
            {
                "phase": phase_label(step, label),
                "step": step,
                "label": label,
                "status": status,
                "id": entry.get("id"),
                "elapsed_ms": entry.get("elapsed_ms"),
                "duration_ms": entry.get("duration_ms"),
                "ts": entry.get("ts"),
                "detail": entry.get("detail"),
            },
        )

    def on_delta(piece: str) -> None:
        if cancel_event.is_set():
            raise JobCancelled()
        if not piece:
            return
        text = piece
        if continuation_prefix and not getattr(on_delta, "_trimmed", False):
            text = trim_overlap(continuation_prefix, piece)
            on_delta._trimmed = True  # type: ignore[attr-defined]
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

    trace = Trace(on_step=on_step)
    emit_status("start", "准备本轮处理", "running")
    store.update_run(stream_id, status=STATUS_RUNNING)

    try:
        response = agent.chat_enhanced(
            user_id,
            message,
            conversation_id,
            trace=trace,
            user_location=request.get("location") or None,
            start_new=start_new,
            on_delta=on_delta,
            cancel_event=cancel_event,
            plan_action=request.get("plan_action"),
        )
    except (JobCancelled, __import__("asyncio").CancelledError):
        store.finish_run(stream_id, STATUS_CANCELLED, error={"code": "CANCELLED", "message": "本轮已停止。"})
        store.append_event(stream_id, EVENT_ERROR, {"code": "CANCELLED", "message": "本轮已停止。"})
        _log.info("[stream-run] %s cancelled", stream_id)
        return
    except Exception as exc:  # noqa: BLE001 —— 兜底成公开错误
        from agent.llm_wait import public_wait_error

        public = public_wait_error(exc)
        error = (
            {"code": public["code"], "message": public["message"]}
            if public
            else {"code": "INTERNAL", "message": "本轮回答未能完成,请稍后重试。"}
        )
        store.finish_run(stream_id, STATUS_FAILED, error=error)
        store.append_event(stream_id, EVENT_ERROR, error)
        _log.warning("[stream-run] %s failed: %s", stream_id, type(exc).__name__)
        return

    result = {
        "message": getattr(response, "message", ""),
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
    }
    store.update_run(stream_id, conversation_id=str(result.get("conversation_id") or ""))
    store.finish_run(stream_id, STATUS_DONE, result=result)
    store.append_event(stream_id, EVENT_RESULT, result)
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
    cancel_event = store.cancel_event(stream_id)
    agent_getter = agent if callable(agent) else (lambda: agent)

    def _worker() -> None:
        set_llm_user = None
        try:
            from llm.client import set_llm_user as _set

            set_llm_user = _set
            _set(user_id)
        except Exception:
            pass
        try:
            from server.chat_jobs import get_chat_job_store

            # 复用既有的账号级并发闸:一个账号同时只跑一轮,超出容量直接拒。
            with get_chat_job_store().inline_turn(user_id):
                execute_run(stream_id, user_id, request, agent_getter(), cancel_event, store=store)
        except Exception as exc:  # noqa: BLE001
            _log.warning("[stream-run] %s worker 失败: %s", stream_id, type(exc).__name__)
            try:
                store.finish_run(
                    stream_id,
                    STATUS_FAILED,
                    error={"code": "INTERNAL", "message": "本轮回答未能完成,请稍后重试。"},
                )
                store.append_event(
                    stream_id,
                    EVENT_ERROR,
                    {"code": "INTERNAL", "message": "本轮回答未能完成,请稍后重试。"},
                )
            except Exception:
                pass
        finally:
            if set_llm_user is not None:
                try:
                    set_llm_user(None)
                except Exception:
                    pass
            store.release_cancel_event(stream_id)

    thread = threading.Thread(target=_worker, name=f"stream-run-{stream_id[-6:]}", daemon=True)
    thread.start()
    return thread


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
]
