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
        if not self._slots.acquire(blocking=False):
            raise RuntimeLimit("TOOL_CAPACITY", "工具执行繁忙，请稍后重试；本次工具未启动。")
        try:
            context = contextvars.copy_context()
            future = self._pool.submit(context.run, call)
        except BaseException:
            self._slots.release()
            raise
        future.add_done_callback(lambda _future: self._slots.release())
        try:
            return future.result(timeout=timeout_seconds)
        except FutureTimeout as exc:
            # Never release this slot here, cancel/retry the call, or wait for
            # executor shutdown: the operation may still be in flight.
            raise RuntimeLimit(
                "TOOL_TIMEOUT", "工具等待超时，已启动的操作可能仍在运行，请勿立即重复提交。",
                may_still_run=True,
            ) from exc

    def shutdown(self, *, wait: bool = True):
        """For owned/test instances. The shared runtime lives with the process."""
        self._pool.shutdown(wait=wait, cancel_futures=False)


_tool_runtime = BoundedToolRuntime()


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
    _started_at: float = field(init=False)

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
        if self.remaining_seconds <= 0:
            raise RuntimeLimit("RUN_DEADLINE", "本轮时间预算已用完，未继续启动模型或工具。")

    def before_model(self):
        self.check_time()
        if self.model_calls >= self.max_model_calls:
            raise RuntimeLimit("MODEL_CALL_BUDGET", "本轮模型调用预算已用完。")
        self.model_calls += 1

    def before_tool(self):
        self.check_time()
        if self.tool_calls >= self.max_tool_calls:
            raise RuntimeLimit("TOOL_CALL_BUDGET", "本轮工具调用次数已达上限，该工具未启动。")
        self.tool_calls += 1

    def summary(self) -> dict:
        return {
            "model_calls": self.model_calls, "max_model_calls": self.max_model_calls,
            "tool_calls": self.tool_calls, "max_tool_calls": self.max_tool_calls,
            "deadline_exceeded": self.remaining_seconds <= 0,
            "timeout_seconds": self.timeout_seconds, "deadline_mode": "cooperative",
        }


class BudgetedLLM:
    """A single proxy also covers reflector and revision SDK calls."""

    def __init__(self, client, budget: RunBudget):
        self.client = client
        self.budget = budget
        self.last_limit = None

    def chat(self, *args, **kwargs):
        try:
            self.budget.before_model()
        except RuntimeLimit as exc:
            self.last_limit = exc.code
            raise
        return self.client.chat(*args, **kwargs)

    def __getattr__(self, key):
        return getattr(self.client, key)
