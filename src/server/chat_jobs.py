"""Bounded, account-owned chat jobs for HTTP transports that buffer SSE.

Jobs only retain transport state in memory. Conversation persistence remains the
agent's responsibility; a failed poll never starts another conversation turn.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
import logging
import secrets
import threading
import time
from typing import Any, Callable

from server.errors import APIError

_log = logging.getLogger(__name__)


def _invoke(run: Callable, on_step: Callable, on_delta: Callable, cancel_event: threading.Event):
    """调用本轮工作函数,兼容两种签名。

    旧:`run(on_step)`
    新:`run(on_step, on_delta, cancel_event)` —— 支持真 token 流 + 中止。
    """
    try:
        import inspect

        positional = [
            p for p in inspect.signature(run).parameters.values()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
    except (TypeError, ValueError):
        positional = []
    if len(positional) >= 3:
        return run(on_step, on_delta, cancel_event)
    return run(on_step)


class ChatJobCancelled(BaseException):
    """用户点了「停止」,worker 主动中止本轮(不写 result)。

    与 `agent.trace.JobCancelled` 同源:继承 BaseException 才不会被执行链上的
    `except Exception` 兜底吞掉。
    """


@dataclass
class _Job:
    user_id: str
    status: str = "running"
    cursor: int = 0
    events: deque = field(default_factory=lambda: deque(maxlen=1024))
    result: Any = None
    error: Any = None
    completed_at: float | None = None
    # 2026-10:中止 + 真 token 流
    cancel_event: threading.Event = field(default_factory=threading.Event)
    delta_buf: str = ""
    last_flush: float = 0.0


class ChatJobStore:
    """At most one running turn per account and eight per process."""

    def __init__(self, max_running=8, ttl_seconds=600, max_completed=64, clock=time.monotonic):
        self.max_running = max_running
        self.ttl_seconds = ttl_seconds
        self.max_completed = max_completed
        self._clock = clock
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.RLock()

    def _cleanup(self):
        now = self._clock()
        completed = sorted(
            ((key, job) for key, job in self._jobs.items() if job.completed_at is not None),
            key=lambda item: item[1].completed_at,
        )
        excess = max(0, len(completed) - self.max_completed)
        for index, (key, job) in enumerate(completed):
            if index < excess or now - job.completed_at >= self.ttl_seconds:
                self._jobs.pop(key, None)

    def start(self, user_id: str, run: Callable, audit: Callable | None = None) -> str:
        with self._lock:
            self._cleanup()
            # 已被要求中止的 job 仍可能在跑(等 LLM 返回),但它不该再挡住用户发下一条。
            running = [job for job in self._jobs.values()
                       if job.status == "running" and not job.cancel_event.is_set()]
            if any(job.user_id == user_id for job in running):
                raise APIError("CONFLICT", "上一条消息仍在处理，请等待其完成。")
            if len(running) >= self.max_running:
                raise APIError("RATE_LIMITED", "当前处理人数较多，请稍后发送。")
            job_id = secrets.token_urlsafe(24)
            job = self._jobs[job_id] = _Job(user_id=user_id)

        def _push(entry):
            with self._lock:
                job.cursor += 1
                job.events.append((job.cursor, deepcopy(entry)))

        def emit(entry):
            # 每记录一步 trace 就检查一次是否被要求中止 —— 长任务最迟一步后退出。
            if job.cancel_event.is_set():
                raise ChatJobCancelled()
            _push(entry)

        def emit_delta(text):
            """真 token 流:把增量文本合并成 delta 事件(节流,避免刷爆事件队列)。"""
            if not text:
                return
            if job.cancel_event.is_set():
                raise ChatJobCancelled()
            with self._lock:
                job.delta_buf += text
                now = self._clock()
                if len(job.delta_buf) >= 24 or now - job.last_flush >= 0.12:
                    _push({"type": "delta", "text": job.delta_buf})
                    job.delta_buf = ""
                    job.last_flush = now

        def flush_deltas():
            with self._lock:
                if job.delta_buf:
                    _push({"type": "delta", "text": job.delta_buf})
                    job.delta_buf = ""
                job.last_flush = self._clock()

        def work():
            # Fresh threads do not inherit request ContextVars. Set both contexts
            # explicitly, and clear them even when key selection/agent calls fail.
            set_llm_user = None
            outcome = 500
            try:
                from llm.client import set_llm_user
                from observability.trace import with_trace
                set_llm_user(user_id)
                with with_trace():
                    result = _invoke(run, emit, emit_delta, job.cancel_event)
                flush_deltas()
                with self._lock:
                    if job.cancel_event.is_set():
                        # 用户已按停止:即使这一轮刚好跑完,也不把结果当成"已完成"下发。
                        job.status = "cancelled"
                    else:
                        job.result = deepcopy(result)
                        job.status = "done"
                outcome = 200
            except ChatJobCancelled:
                flush_deltas()
                with self._lock:
                    job.status = "cancelled"
                outcome = 499
            except Exception as exc:
                from agent.conversation_store import ConversationOwnershipError
                if isinstance(exc, ConversationOwnershipError):
                    error = {"code": "FORBIDDEN", "message": "无权访问该对话。"}
                    outcome = 403
                else:
                    # Provider exceptions can contain API keys, prompts or URLs.
                    # Only a stable public error escapes the worker.
                    error = {"code": "INTERNAL", "message": "本轮回答未能完成，请检查服务状态。"}
                    _log.warning("chat job failed: job=%s type=%s", job_id, type(exc).__name__)
                with self._lock:
                    job.error = error
                    job.status = "failed"
            finally:
                if set_llm_user:
                    set_llm_user(None)
                with self._lock:
                    job.completed_at = self._clock()
                    self._cleanup()
                if audit:
                    try:
                        audit(job_id, outcome)
                    except Exception:
                        _log.warning("chat job audit failed: job=%s", job_id)

        try:
            threading.Thread(target=work, name=f"chat-job-{job_id[:8]}", daemon=True).start()
        except Exception:
            with self._lock:
                self._jobs.pop(job_id, None)
            raise APIError("DEPENDENCY_DOWN", "当前无法开始处理，请稍后发送。")
        return job_id

    def cancel(self, user_id: str, job_id: str) -> bool:
        """请求中止本轮(owner 校验)。

        Returns:
            True 表示已发出中止信号;False 表示该轮已结束(无需中止)。
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.user_id != user_id:
                raise APIError("NOT_FOUND", "本轮处理记录不存在或已过期。")
            if job.status != "running":
                return False
            job.cancel_event.set()
            return True

    def poll(self, user_id: str, job_id: str, after: int = 0) -> dict:
        with self._lock:
            self._cleanup()
            job = self._jobs.get(job_id)
            # Identical response for absent, expired and another account's jobs.
            if job is None or job.user_id != user_id:
                raise APIError("NOT_FOUND", "本轮处理记录不存在或已过期。")
            # 已请求中止但 worker 还在等 LLM 返回时,立刻向客户端呈现"已停止",
            # 前端不用继续轮询;worker 退出后状态同样是 cancelled。
            status = "cancelled" if (job.cancel_event.is_set() and job.status == "running") else job.status
            return deepcopy({
                "job_id": job_id,
                "status": status,
                "cursor": job.cursor,
                "events": [entry for cursor, entry in job.events if cursor > after],
                "result": job.result if status == "done" else None,
                "error": job.error if status == "failed" else None,
            })


_store = ChatJobStore()


def get_chat_job_store() -> ChatJobStore:
    return _store
