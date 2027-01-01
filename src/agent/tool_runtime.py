"""Bounded tool execution and request-scoped cooperative ReAct budgets.

A timeout stops waiting, not a Python worker. Slots are released only when the
underlying future actually finishes; there is no unbounded executor queue.
"""
from __future__ import annotations

import contextvars
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from typing import Any, Callable


class RuntimeLimit(RuntimeError):
    def __init__(self, code: str, message: str, *, may_still_run: bool = False):
        super().__init__(message)
        self.code = code
        self.may_still_run = may_still_run


class BoundedToolRuntime:
    """Shared execution capacity with nonblocking admission and no retries."""

    def __init__(self, max_workers: int = 4):
        self.max_workers = max_workers
        self._slots = threading.BoundedSemaphore(max_workers)
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="agent-tool")

    def execute(self, call: Callable[[], Any], timeout_seconds: float = 30.0):
        timeout_seconds = float(timeout_seconds)
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise RuntimeLimit("RUN_DEADLINE", "本轮时间预算已用完，工具未启动。")
        from agent.run_context import current_run
        from agent.trace import JobCancelled
        from asyncio import CancelledError
        run = current_run()
        if run is not None:
            run.checkpoint()
        if not self._slots.acquire(blocking=False):
            raise RuntimeLimit("TOOL_CAPACITY", "工具执行繁忙，请稍后重试；本次工具未启动。")
        try:
            if run is not None:
                run.budget.begin_tool_operation()
        except BaseException:
            self._slots.release()
            raise
        release_lock = threading.Lock()
        released = False
        def complete(_future=None):
            nonlocal released
            with release_lock:
                if released:
                    return
                released = True
            try:
                if run is not None:
                    run.budget.finish_tool_operation()
            finally:
                self._slots.release()
        try:
            context = contextvars.copy_context()
            deadline = time.monotonic() + timeout_seconds

            def invoke():
                # A worker may first get CPU after the caller has stopped waiting.
                if run is not None:
                    run.checkpoint()
                    if time.monotonic() >= deadline:
                        raise RuntimeLimit("TOOL_TIMEOUT", "工具等待时间已用完，工具未启动。")
                return call()

            future = self._pool.submit(context.run, invoke)
        except BaseException:
            complete()
            raise
        future.add_done_callback(complete)
        propagating_control = False
        try:
            if run is None:
                return future.result(timeout=timeout_seconds)
            while True:
                run.checkpoint()
                remaining = max(0.0, deadline - time.monotonic())
                try:
                    return future.result(timeout=min(.05, remaining))
                except FutureTimeout:
                    # Completion may race the poll timeout. Re-read the actual
                    # completed outcome; this never resubmits the operation.
                    if future.done():
                        return future.result()
                    if time.monotonic() >= deadline:
                        raise
        except (JobCancelled, CancelledError, KeyboardInterrupt, SystemExit):
            propagating_control = True
            raise
        except FutureTimeout as exc:
            # Never release this slot here, cancel/retry the call, or wait for
            # executor shutdown: the operation may still be in flight.
            raise RuntimeLimit(
                "TOOL_TIMEOUT", "工具等待超时，已启动的操作可能仍在运行，请勿立即重复提交。",
                may_still_run=True,
            ) from exc
        finally:
            if run is not None and not propagating_control:
                run.checkpoint()

    def shutdown(self, *, wait: bool = True):
        """For owned/test instances. The shared runtime lives with the process."""
        self._pool.shutdown(wait=wait, cancel_futures=False)


import os as _os
_tool_runtime = BoundedToolRuntime(max_workers=max(4, min(int(_os.environ.get("TOOL_MAX_WORKERS", "8") or 8), 32)))


def get_tool_runtime() -> BoundedToolRuntime:
    return _tool_runtime


@dataclass
class RunBudget:
    """Admission deadline, not cancellation of an already-started SDK call."""

    timeout_seconds: float = 120.0
    max_tool_calls: int = 8
    max_model_calls: int = 7
    clock: Callable[[], float] = time.monotonic
    model_calls: int = 0
    tool_calls: int = 0
    cancel_event: Any = field(default=None, repr=False)
    _started_at: float = field(init=False)
    provider_attempts: int = field(default=0, init=False)
    llm_transport_attempts: int = field(default=0, init=False)
    llm_in_flight: int = field(default=0, init=False)
    llm_streams_in_flight: int = field(default=0, init=False)
    llm_async_in_flight: int = field(default=0, init=False)
    tool_in_flight: int = field(default=0, init=False)
    _stop_code: str | None = field(default=None, init=False, repr=False)
    _lock: Any = field(default_factory=threading.RLock, init=False, repr=False)

    def __post_init__(self):
        self.timeout_seconds = float(self.timeout_seconds)
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds < 0:
            raise ValueError("timeout_seconds must be finite and nonnegative")
        self.max_tool_calls = max(0, min(int(self.max_tool_calls), 32))
        self.max_model_calls = max(0, min(int(self.max_model_calls), 16))
        self._started_at = self.clock()

    @property
    def remaining_seconds(self) -> float:
        return max(0.0, self.timeout_seconds - (self.clock() - self._started_at))

    def check_time(self):
        with self._lock:
            if self._stop_code is None:
                if self.cancel_event is not None and self.cancel_event.is_set():
                    self._stop_code = 'CANCELLED'
                elif self.remaining_seconds <= 0:
                    self._stop_code = 'RUN_DEADLINE'
            self._raise_stop()

    def _raise_stop(self):
        if self._stop_code == 'CANCELLED':
            from agent.trace import JobCancelled
            raise JobCancelled()
        messages = {'RUN_DEADLINE': '本轮时间预算已用完，未继续启动模型或工具。',
                    'MODEL_CALL_BUDGET': '本轮模型调用预算已用完。',
                    'TOOL_CALL_BUDGET': '本轮工具调用次数已达上限，该工具未启动。',
                    'LLM_WAIT_TIMEOUT': '本轮模型等待已超时，已启动的操作可能仍在运行，请勿立即重复提交。',
                    'LLM_CAPACITY': '模型执行容量已占满，本次模型请求未启动。'}
        if self._stop_code is not None:
            raise RuntimeLimit(self._stop_code, messages[self._stop_code],
                               may_still_run=self.llm_in_flight + self.llm_streams_in_flight + self.llm_async_in_flight + self.tool_in_flight > 0)

    def before_model(self):
        with self._lock:
            self.check_time()
            if self.model_calls >= self.max_model_calls:
                self._stop_code = 'MODEL_CALL_BUDGET'
                self._raise_stop()
            self.model_calls += 1

    def before_tool(self):
        with self._lock:
            self.check_time()
            if self.tool_calls >= self.max_tool_calls:
                self._stop_code = 'TOOL_CALL_BUDGET'
                self._raise_stop()
            self.tool_calls += 1

    def before_provider(self):
        """Count a hooked HTTP admission; this does not add a new quota."""
        with self._lock:
            self.check_time()
            self.provider_attempts += 1

    def before_llm_transport(self):
        with self._lock:
            self.check_time()
            self.llm_transport_attempts += 1

    def mark_cancelled(self):
        """Record owner-task cancellation without replacing CancelledError."""
        with self._lock:
            if self._stop_code is None:
                self._stop_code = 'CANCELLED'

    def begin_tool_operation(self):
        with self._lock:
            self.check_time()
            self.tool_in_flight += 1

    def finish_tool_operation(self):
        with self._lock:
            if self.tool_in_flight <= 0:
                raise RuntimeError('no active tool operation to finish')
            self.tool_in_flight -= 1

    def begin_llm_operation(self, *, stream=False, asynchronous=False):
        with self._lock:
            self.check_time()
            if asynchronous:
                self.llm_async_in_flight += 1
            elif stream:
                self.llm_streams_in_flight += 1
            else:
                self.llm_in_flight += 1

    def finish_llm_operation(self, *, stream=False, asynchronous=False):
        with self._lock:
            if asynchronous:
                self.llm_async_in_flight -= 1
            elif stream:
                self.llm_streams_in_flight -= 1
            else:
                self.llm_in_flight -= 1

    def stop_llm_wait(self, code):
        if code not in ('LLM_WAIT_TIMEOUT', 'LLM_CAPACITY'):
            raise ValueError('invalid LLM wait stop')
        with self._lock:
            self.check_time()
            self._stop_code = code
            self._raise_stop()

    def summary(self) -> dict:
        with self._lock:
            result = {
                "model_calls": self.model_calls, "max_model_calls": self.max_model_calls,
                "model_call_scope": "domain_reservations_and_configured_native_entries",
                "tool_calls": self.tool_calls, "max_tool_calls": self.max_tool_calls,
                "tool_in_flight": self.tool_in_flight,
                "tool_wait_scope": "bound_tool_runtime_futures",
                "tool_count_observed_at": "snapshot_creation",
                "provider_attempts": self.provider_attempts,
                "provider_attempt_scope": "travel_http_hooks",
                "llm_transport_attempts": self.llm_transport_attempts,
                "llm_transport_scope": "configured_client_hooks_including_auth",
                "llm_in_flight": self.llm_in_flight,
                "llm_wait_scope": "bound_sync_client_operations",
                "llm_streams_in_flight": self.llm_streams_in_flight,
                "llm_stream_scope": "bound_sdk_stream_lifecycles",
                "llm_async_in_flight": self.llm_async_in_flight,
                "llm_async_scope": "bound_openai_async_operations",
                "deadline_exceeded": self._stop_code == 'RUN_DEADLINE' or self.remaining_seconds <= 0,
                "timeout_seconds": self.timeout_seconds, "deadline_mode": "cooperative",
            }
            if self._stop_code is not None:
                result['stop_code'] = self._stop_code
            return result


class BudgetedLLM:
    """A single proxy also covers reflector and revision SDK calls."""

    def __init__(self, client, budget: RunBudget):
        self.client = client
        self.budget = budget
        self.last_limit = None

    def chat(self, *args, **kwargs):
        from agent.model_admission import reserve_model_call
        try:
            with reserve_model_call(self.budget):
                return self.client.chat(*args, **kwargs)
        except RuntimeLimit as exc:
            self.last_limit = exc.code
            raise

    def chat_stream(self, *args, **kwargs):
        from agent.model_admission import reserve_model_call
        try:
            with reserve_model_call(self.budget):
                yield from self.client.chat_stream(*args, **kwargs)
        except RuntimeLimit as exc:
            self.last_limit = exc.code
            raise

    def chat_stream_with_tools(self, *args, **kwargs):
        from agent.model_admission import reserve_model_call
        try:
            with reserve_model_call(self.budget):
                return self.client.chat_stream_with_tools(*args, **kwargs)
        except RuntimeLimit as exc:
            self.last_limit = exc.code
            raise

    def __getattr__(self, key):
        return getattr(self.client, key)
