"""Asyncio Concurrent Execution Engine for Green Agent (Codex-Inspired Non-Blocking Runtime).

Provides structured concurrency over I/O-bound agent operations:
  - Bounded `asyncio.Semaphore` fan-out (`gather_bounded`) with per-task `asyncio.wait_for`
    timeouts, isolated error containment, and cooperative cancellation propagation.
  - Persistent pooled `httpx.AsyncClient` for external HTTP/LLM/MCP/weather/AMap calls
    (eliminating per-request TCP/TLS teardown).
  - Safe sync-to-async bridge (`run_async_safe`) so the existing synchronous
    `BoundedThreadingHTTPServer` and worker threads can invoke async pipelines seamlessly
    without event-loop conflicts, while remaining 100% ASGI/FastAPI-ready.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, asdict
import threading
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

try:
    import httpx
except Exception:
    httpx = None  # type: ignore


@dataclass(frozen=True)
class AsyncTaskSpec:
    task_id: str
    fn: Callable[[], Awaitable[Any]]
    timeout_seconds: float = 10.0
    domain: str = "general"


@dataclass
class AsyncTaskOutcome:
    task_id: str
    domain: str
    status: str  # "done" | "timeout" | "error" | "cancelled"
    output: Any = None
    error: Optional[str] = None
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class AsyncBatchReport:
    outcomes: List[AsyncTaskOutcome]
    wall_elapsed_ms: float
    sum_task_ms: float
    succeeded: int
    failed: int

    @property
    def parallel_speedup(self) -> float:
        if self.wall_elapsed_ms <= 0:
            return 1.0
        return round(self.sum_task_ms / self.wall_elapsed_ms, 2)

    def by_id(self) -> Dict[str, AsyncTaskOutcome]:
        return {o.task_id: o for o in self.outcomes}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "wall_elapsed_ms": self.wall_elapsed_ms,
            "sum_task_ms": self.sum_task_ms,
            "parallel_speedup": self.parallel_speedup,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "outcomes": [o.to_dict() for o in self.outcomes],
        }


async def gather_bounded(
    tasks: Sequence[AsyncTaskSpec],
    *,
    max_concurrency: int = 6,
    cancel_event: Optional[threading.Event] = None,
) -> AsyncBatchReport:
    """Execute heterogeneous async tasks concurrently with strict semaphore + per-task timeouts."""
    if not tasks:
        return AsyncBatchReport([], 0.0, 0.0, 0, 0)

    sem = asyncio.Semaphore(max(1, min(int(max_concurrency), 16)))
    wall_t0 = time.perf_counter()

    async def _run_one(spec: AsyncTaskSpec) -> AsyncTaskOutcome:
        if cancel_event is not None and cancel_event.is_set():
            return AsyncTaskOutcome(spec.task_id, spec.domain, "cancelled", error="cancelled_before_start")
        t0 = time.perf_counter()
        async with sem:
            if cancel_event is not None and cancel_event.is_set():
                return AsyncTaskOutcome(spec.task_id, spec.domain, "cancelled", error="cancelled_in_queue")
            try:
                out = await asyncio.wait_for(spec.fn(), timeout=max(0.05, float(spec.timeout_seconds)))
                ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return AsyncTaskOutcome(spec.task_id, spec.domain, "done", output=out, elapsed_ms=ms)
            except asyncio.TimeoutError:
                ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return AsyncTaskOutcome(spec.task_id, spec.domain, "timeout", error=f"timeout>{spec.timeout_seconds}s", elapsed_ms=ms)
            except asyncio.CancelledError:
                ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return AsyncTaskOutcome(spec.task_id, spec.domain, "cancelled", error="cancelled", elapsed_ms=ms)
            except Exception as exc:
                ms = round((time.perf_counter() - t0) * 1000.0, 2)
                return AsyncTaskOutcome(spec.task_id, spec.domain, "error", error=f"{type(exc).__name__}: {exc}", elapsed_ms=ms)

    outcomes = await asyncio.gather(*(_run_one(t) for t in tasks))
    wall_ms = round((time.perf_counter() - wall_t0) * 1000.0, 2)
    sum_ms = round(sum(o.elapsed_ms for o in outcomes), 2)
    succeeded = sum(1 for o in outcomes if o.status == "done")
    failed = len(outcomes) - succeeded
    return AsyncBatchReport(list(outcomes), wall_ms, sum_ms, succeeded, failed)


async def run_sync_in_async(fn: Callable[[], Any]) -> Any:
    """Wrap a blocking sync function safely inside asyncio.to_thread."""
    return await asyncio.to_thread(fn)


def run_async_safe(coro: Awaitable[Any]) -> Any:
    """Bridge async coroutines safely from either sync threads or an already-running event loop."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    # Already inside a running event loop: execute cleanly on a dedicated worker loop thread
    result_box: Dict[str, Any] = {}
    error_box: List[BaseException] = []

    def _runner():
        try:
            result_box["value"] = asyncio.run(coro)
        except BaseException as exc:
            error_box.append(exc)

    t = threading.Thread(target=_runner, name="green-async-bridge", daemon=True)
    t.start()
    t.join()
    if error_box:
        raise error_box[0]
    return result_box.get("value")


class SharedAsyncHttpPool:
    """Lazy pooled httpx.AsyncClient with HTTP keep-alive & bounded connection limits."""

    def __init__(self, *, max_connections: int = 32, max_keepalive: int = 16, timeout: float = 15.0) -> None:
        self._max_connections = max_connections
        self._max_keepalive = max_keepalive
        self._timeout = timeout
        self._clients: Dict[int, Any] = {}

    def get_client(self):
        if httpx is None:
            raise RuntimeError("httpx not installed")
        loop = asyncio.get_running_loop()
        lid = id(loop)
        client = self._clients.get(lid)
        if client is None or getattr(client, "is_closed", False):
            limits = httpx.Limits(
                max_connections=self._max_connections,
                max_keepalive_connections=self._max_keepalive,
            )
            client = httpx.AsyncClient(timeout=self._timeout, limits=limits)
            self._clients[lid] = client
        return client


_HTTP_POOL = SharedAsyncHttpPool()


def get_async_http_pool() -> SharedAsyncHttpPool:
    return _HTTP_POOL


__all__ = [
    "AsyncTaskSpec",
    "AsyncTaskOutcome",
    "AsyncBatchReport",
    "gather_bounded",
    "run_sync_in_async",
    "run_async_safe",
    "SharedAsyncHttpPool",
    "get_async_http_pool",
]
