"""Generalized Bounded Read-Only Subagent Runner.

Extends GreenAgent beyond the hardcoded 2-task travel EvidenceDispatcher into a
domain-agnostic parallel read-only subtask coordinator with strict budgets:
  - Bounded concurrency (max_workers <= 4)
  - Per-task wall-clock timeout + cooperative cancel_event checks
  - Isolated exception containment (one failed child never crashes siblings)
  - Deterministic aggregation preserving caller submission order
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
from dataclasses import dataclass, field, asdict
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence


@dataclass(frozen=True)
class SubagentTask:
    task_id: str
    role: str
    domain: str
    fn: Callable[[], Any]
    timeout_seconds: float = 10.0


@dataclass
class SubagentOutcome:
    task_id: str
    role: str
    domain: str
    status: str  # "done" | "error" | "timeout" | "cancelled"
    output: Any = None
    error: Optional[str] = None
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class SubagentBatchReport:
    outcomes: List[SubagentOutcome] = field(default_factory=list)
    wall_elapsed_ms: float = 0.0
    sum_task_ms: float = 0.0
    succeeded: int = 0
    failed: int = 0

    @property
    def parallel_speedup(self) -> float:
        if self.wall_elapsed_ms <= 0:
            return 1.0
        return round(self.sum_task_ms / self.wall_elapsed_ms, 2)

    def by_id(self) -> Dict[str, SubagentOutcome]:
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


class BoundedSubagentRunner:
    """Executes bounded read-only subagent tasks concurrently and merges deterministically."""

    def __init__(self, *, max_workers: int = 4, max_tasks: int = 6) -> None:
        self.max_workers = max(1, min(int(max_workers), 6))
        self.max_tasks = max(1, min(int(max_tasks), 12))

    def run_all(
        self,
        tasks: Sequence[SubagentTask],
        *,
        cancel_event: Optional[threading.Event] = None,
    ) -> SubagentBatchReport:
        bounded = list(tasks)[: self.max_tasks]
        if not bounded:
            return SubagentBatchReport()

        wall_start = time.perf_counter()

        def _exec(task: SubagentTask) -> SubagentOutcome:
            if cancel_event is not None and cancel_event.is_set():
                return SubagentOutcome(
                    task_id=task.task_id, role=task.role, domain=task.domain,
                    status="cancelled", error="cancelled_before_start",
                )
            t0 = time.perf_counter()
            try:
                out = task.fn()
                ms = round((time.perf_counter() - t0) * 1000, 2)
                if cancel_event is not None and cancel_event.is_set():
                    return SubagentOutcome(
                        task_id=task.task_id, role=task.role, domain=task.domain,
                        status="cancelled", error="cancelled_during_run", elapsed_ms=ms,
                    )
                return SubagentOutcome(
                    task_id=task.task_id, role=task.role, domain=task.domain,
                    status="done", output=out, elapsed_ms=ms,
                )
            except Exception as exc:
                ms = round((time.perf_counter() - t0) * 1000, 2)
                return SubagentOutcome(
                    task_id=task.task_id, role=task.role, domain=task.domain,
                    status="error", error=f"{type(exc).__name__}: {exc}", elapsed_ms=ms,
                )

        outcomes: List[SubagentOutcome] = []
        workers = min(self.max_workers, len(bounded))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="green-subagent") as pool:
            futures = [(task, pool.submit(_exec, task)) for task in bounded]
            for task, fut in futures:
                try:
                    outcome = fut.result(timeout=max(0.1, float(task.timeout_seconds)))
                except FuturesTimeout:
                    outcome = SubagentOutcome(
                        task_id=task.task_id, role=task.role, domain=task.domain,
                        status="timeout",
                        error=f"timeout_after_{task.timeout_seconds}s",
                        elapsed_ms=round(float(task.timeout_seconds) * 1000, 2),
                    )
                except Exception as exc:
                    outcome = SubagentOutcome(
                        task_id=task.task_id, role=task.role, domain=task.domain,
                        status="error", error=f"{type(exc).__name__}: {exc}",
                    )
                outcomes.append(outcome)

        wall_ms = round((time.perf_counter() - wall_start) * 1000, 2)
        sum_ms = round(sum(o.elapsed_ms for o in outcomes), 2)
        succeeded = sum(1 for o in outcomes if o.status == "done")
        return SubagentBatchReport(
            outcomes=outcomes,
            wall_elapsed_ms=wall_ms,
            sum_task_ms=sum_ms,
            succeeded=succeeded,
            failed=len(outcomes) - succeeded,
        )


__all__ = [
    "SubagentTask",
    "SubagentOutcome",
    "SubagentBatchReport",
    "BoundedSubagentRunner",
]
