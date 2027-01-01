"""Bounded, account-owned chat jobs for HTTP transports that buffer SSE.

Events/results remain in memory; the default store persists admission phases.
Conversation persistence remains the agent's responsibility. Polls never replay.
"""
from __future__ import annotations

from asyncio import CancelledError
from collections import deque
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
import logging
import os
import queue
import secrets
import threading
import time
from typing import Any, Callable

from server.errors import APIError
from agent.trace import JobCancelled

_log = logging.getLogger(__name__)


class _WorkerPool:
    """Fixed daemon workers; admission is bounded by ChatJobStore.

    Python's standard executor joins running provider calls during interpreter
    exit. These workers preserve the server's bounded shutdown behavior even
    if an external SDK fails to honor its timeout.
    """

    def __init__(self, max_workers):
        self._max_workers = max_workers
        self._tasks = queue.SimpleQueue()
        self._threads = []
        self._lock = threading.Lock()
        self._closed = False

    def submit(self, fn):
        with self._lock:
            if self._closed:
                raise RuntimeError("Worker pool is closed")
            self._threads = [thread for thread in self._threads if thread.is_alive()]
            if len(self._threads) < self._max_workers:
                thread = threading.Thread(target=self._work, name=f"chat-worker-{len(self._threads) + 1}",
                                          daemon=True)
                thread.start()
                self._threads.append(thread)
            self._tasks.put(fn)

    def _work(self):
        while True:
            fn = self._tasks.get()
            if fn is None:
                return
            fn()

    def shutdown(self, wait=False):
        with self._lock:
            if not self._closed:
                self._closed = True
                for _ in self._threads:
                    self._tasks.put(None)
            threads = list(self._threads)
        if wait:
            for thread in threads:
                thread.join()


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


class ChatJobCancelled(JobCancelled):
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
    started_at: float | None = None
    # 2026-10:中止 + 真 token 流
    cancel_event: threading.Event = field(default_factory=threading.Event)
    delta_buf: str = ""
    last_flush: float = 0.0


class ChatJobStore:
    """Bound actual provider work, pending jobs and per-account mutations.

    A cancellation signal cannot stop a blocking provider immediately. Its
    account and capacity remain reserved until the worker really exits.
    """

    def __init__(self, max_running=8, ttl_seconds=600, max_completed=64, clock=time.monotonic,
                 max_queued=0, receipt_store=None):
        self.max_running = max(1, int(max_running))
        self.max_queued = max(0, int(max_queued))
        self.ttl_seconds = ttl_seconds
        self.max_completed = max_completed
        self._clock = clock
        self._jobs: dict[str, _Job] = {}
        self._lock = threading.RLock()
        self._accounts: dict[str, str] = {}
        self._slots = threading.BoundedSemaphore(self.max_running)
        self._executor = _WorkerPool(self.max_running)
        self._closed = False
        self._receipt_store = receipt_store

    def _receipts(self):
        # The production factory is lazy: imports/constructors and missing polls
        # do not initialize schema or an agent. Called with the store lock held.
        if callable(self._receipt_store):
            self._receipt_store = self._receipt_store()
        return self._receipt_store

    def _record(self, phase, user_id, job_id, *args):
        try:
            receipts = self._receipts()
            if receipts is not None:
                getattr(receipts, phase)(user_id, job_id, *args)
        except Exception:
            from server.job_receipts import unavailable
            raise unavailable() from None

    def _check_account(self, user_id):
        if self._closed:
            raise APIError("DEPENDENCY_DOWN", "服务正在关闭，请稍后发送。", retry_after=2)
        if user_id in self._accounts:
            raise APIError("CONFLICT", "上一条消息仍在处理或停止中，请等待其结束。", retry_after=2)

    def account_busy(self, user_id: str) -> bool:
        """该账号是否还有正在处理的一轮(持久化流式运行的准入检查)。"""
        with self._lock:
            return user_id in self._accounts

    def reserve_stream_turn(self, user_id: str):
        """Reserve one bounded account slot before a durable run gets HTTP 202."""
        reservation = secrets.token_urlsafe(12)
        with self._lock:
            self._check_account(user_id)
            if len(self._accounts) >= self.max_running + self.max_queued:
                raise APIError("RATE_LIMITED", "当前处理人数较多，请稍后发送。", retry_after=2)
            self._accounts[user_id] = reservation

        def release():
            with self._lock:
                if self._accounts.get(user_id) == reservation:
                    self._accounts.pop(user_id, None)

        return release

    @contextmanager
    def stream_execution_slot(self, cancel_event):
        acquired = False
        try:
            while not acquired:
                if cancel_event.is_set() or self._closed:
                    raise ChatJobCancelled()
                acquired = self._slots.acquire(timeout=0.1)
            if cancel_event.is_set():
                raise ChatJobCancelled()
            yield
        finally:
            if acquired:
                self._slots.release()

    def submit_stream(self, work):
        self._executor.submit(work)

    def _admission_cancel_requested(self, user_id, job_id):
        try:
            with self._lock:
                receipts = self._receipts()
                check = getattr(receipts, 'cancel_requested', None)
                return check(user_id, job_id) if check is not None else False
        except Exception:
            from server.job_receipts import unavailable
            raise unavailable() from None

    @contextmanager
    def inline_turn(self, user_id: str):
        """Share worker/account limits with legacy synchronous and SSE routes."""
        reservation = secrets.token_urlsafe(12)
        with self._lock:
            self._check_account(user_id)
            # Reserved jobs may not have reached a worker yet. Inline calls
            # cannot jump ahead and expand the outstanding-work budget.
            if len(self._accounts) >= self.max_running or not self._slots.acquire(blocking=False):
                raise APIError("RATE_LIMITED", "当前处理人数较多，请稍后发送。", retry_after=2)
            self._accounts[user_id] = reservation
        try:
            yield
        finally:
            with self._lock:
                if self._accounts.get(user_id) == reservation:
                    self._accounts.pop(user_id, None)
                self._slots.release()

    def shutdown(self, wait=False):
        """Signal pending/running jobs; blocking calls still obey provider timeouts."""
        with self._lock:
            self._closed = True
            for job in self._jobs.values():
                if job.completed_at is None:
                    job.cancel_event.set()
        self._executor.shutdown(wait=wait)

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

    def start(self, user_id: str, run: Callable, audit: Callable | None = None, command=None) -> str:
        with self._lock:
            self._cleanup()
            self._check_account(user_id)
            # Include cancelled-but-not-exited jobs and synchronous/SSE turns.
            # The worker pool's internal queue is gated
            # before submission, so outstanding work never exceeds this cap.
            if len(self._accounts) >= self.max_running + self.max_queued:
                raise APIError("RATE_LIMITED", "当前处理人数较多，请稍后发送。", retry_after=2)
            job_id = secrets.token_urlsafe(24)
            if command is None:
                self._record('accept', user_id, job_id)
            else:
                self._record('accept', user_id, job_id, command)
            job = self._jobs[job_id] = _Job(user_id=user_id)
            self._accounts[user_id] = job_id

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
            acquired = False
            try:
                while not acquired:
                    if job.cancel_event.is_set() or self._admission_cancel_requested(user_id, job_id):
                        raise ChatJobCancelled()
                    acquired = self._slots.acquire(timeout=0.1)
                if job.cancel_event.is_set() or self._admission_cancel_requested(user_id, job_id):
                    raise ChatJobCancelled()
                with self._lock:
                    self._record('running', user_id, job_id)
                    job.started_at = self._clock()
                from llm.client import set_llm_user
                from observability.trace import with_trace
                set_llm_user(user_id)
                with with_trace():
                    result = _invoke(run, emit, emit_delta, job.cancel_event)
                flush_deltas()
                with self._lock:
                    if job.cancel_event.is_set() or self._admission_cancel_requested(user_id, job_id):
                        # 用户已按停止:即使这一轮刚好跑完,也不把结果当成"已完成"下发。
                        job.status = "cancelled"
                        outcome = 499
                    else:
                        job.result = deepcopy(result)
                        job.status = "done"
                        outcome = 200
            except (JobCancelled, CancelledError):
                flush_deltas()
                with self._lock:
                    job.status = "cancelled"
                outcome = 499
            except Exception as exc:
                from agent.conversation_store import ConversationOwnershipError
                from agent.routing.state_version import StateConflict, CONFLICT_MESSAGE
                from agent.commands import CommandConflict, CommandUnavailable, CommandInputError
                from server.job_receipts import JobReceiptUnavailable
                if isinstance(exc, JobReceiptUnavailable):
                    from server.job_receipts import unavailable
                    error = {'code': 'DEPENDENCY_DOWN', 'message': str(unavailable())}
                    outcome = 503
                elif isinstance(exc, ConversationOwnershipError):
                    error = {"code": "FORBIDDEN", "message": "无权访问该对话。"}
                    outcome = 403
                elif isinstance(exc, StateConflict):
                    error = {"code": "CONFLICT", "message": CONFLICT_MESSAGE}
                    outcome = 409
                elif isinstance(exc, CommandConflict):
                    error = {'code': 'CONFLICT', 'message': str(exc)}
                    outcome = 409
                elif isinstance(exc, CommandUnavailable):
                    error = {'code': 'DEPENDENCY_DOWN', 'message': str(exc)}
                    outcome = 503
                elif isinstance(exc, CommandInputError):
                    error = {'code': 'BAD_REQUEST', 'message': str(exc)}
                    outcome = 400
                else:
                    # Provider exceptions can contain API keys, prompts or URLs.
                    # Only a stable public error escapes the worker.
                    from agent.llm_wait import public_wait_error
                    error = public_wait_error(exc)
                    if error:
                        outcome = 503
                    else:
                        error = {"code": "INTERNAL", "message": "本轮回答未能完成，请检查服务状态。"}
                        _log.warning("chat job failed: job=%s type=%s", job_id, type(exc).__name__)
                with self._lock:
                    job.error = error
                    job.status = "failed"
            finally:
                if set_llm_user:
                    set_llm_user(None)
                with self._lock:
                    if job.status == "running":
                        # Do not swallow SystemExit/KeyboardInterrupt, but still
                        # leave a terminal, redacted record and release capacity.
                        job.status = "failed"
                        job.error = {"code": "INTERNAL", "message": "本轮回答未能完成，请稍后重试。"}
                    try:
                        self._record('finish', user_id, job_id, job.status)
                    except Exception:
                        from server.job_receipts import unavailable
                        job.status = 'failed'
                        job.result = None
                        job.error = {'code': 'DEPENDENCY_DOWN', 'message': str(unavailable())}
                        outcome = 503
                    job.completed_at = self._clock()
                    if self._accounts.get(user_id) == job_id:
                        self._accounts.pop(user_id, None)
                    if acquired:
                        self._slots.release()
                    self._cleanup()
                if audit:
                    try:
                        audit(job_id, outcome)
                    except Exception:
                        _log.warning("chat job audit failed: job=%s", job_id)

        with self._lock:
            try:
                self._executor.submit(work)
            except Exception:
                self._jobs.pop(job_id, None)
                self._accounts.pop(user_id, None)
                try:
                    self._record('finish', user_id, job_id, 'failed')
                except Exception:
                    pass  # No accepted HTTP response or business execution.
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
            if job is None:
                try:
                    receipts = self._receipts()
                    recovered = receipts.read(user_id, job_id) if receipts is not None else None
                except Exception:
                    from server.job_receipts import unavailable
                    raise unavailable() from None
                if recovered is not None:
                    # No recovered events. Preserve the caller's existing cursor
                    # so a terminal error reaches the current UI after restart.
                    recovered['cursor'] = max(0, after)
                    return deepcopy(recovered)
            # Identical response for absent, expired and another account's jobs.
            if job is None or job.user_id != user_id:
                raise APIError("NOT_FOUND", "本轮处理记录不存在或已过期。")
            # 已请求中止但 worker 还在等 LLM 返回时,立刻向客户端呈现"已停止",
            # 前端不用继续轮询;worker 退出后状态同样是 cancelled。
            status = job.status if job.completed_at is not None else 'running'
            if job.cancel_event.is_set() and status == 'running':
                status = 'cancelled'
            return deepcopy({
                "job_id": job_id,
                "status": status,
                "queued": status == "running" and job.started_at is None,
                "cursor": job.cursor,
                "events": [entry for cursor, entry in job.events if cursor > after],
                "result": job.result if status == "done" else None,
                "error": job.error if status == "failed" else None,
            })


def _limit_from_env(name, default, minimum=0, maximum=256):
    try:
        return max(minimum, min(int(os.environ.get(name, default)), maximum))
    except (TypeError, ValueError):
        return default


def _durable_receipts():
    from server.job_receipts import create_job_receipt_store
    return create_job_receipt_store()


_store = ChatJobStore(
    max_running=_limit_from_env("CHAT_MAX_WORKERS", 8, minimum=1, maximum=64),
    max_queued=_limit_from_env("CHAT_MAX_QUEUED", 192, minimum=0, maximum=1000),
    receipt_store=_durable_receipts,
)


def get_chat_job_store() -> ChatJobStore:
    return _store
