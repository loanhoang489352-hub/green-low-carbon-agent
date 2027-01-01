"""Company orchestrator: classify department, run adapter under a ticket board, emit plans."""
from __future__ import annotations

import uuid
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any, Optional

from . import events, policy as policy_module
from .events import EVENT_PLAN, plan_payload
from .org import PLAN_STEPS
from .policy import ROLE_TOKEN_CAPS
from .scope import scoped_context
from .tickets import TicketBoard

ENERGY_KEYWORDS = (
    "节能", "电费", "水费", "燃气", "空调", "热水器", "家电", "用电", "用水",
    "节气", "节电", "节水", "冰箱", "洗衣机", "照明",
)
TRAVEL_KEYWORDS = (
    "出行", "路线", "怎么走", "通勤", "骑行", "公交", "地铁", "打车", "自驾",
    "高铁", "火车", "出发", "目的地", "行程", "去哪", "导航", "天气",
)


def classify_department(message: str) -> str:
    text = str(message or "")
    if any(k in text for k in ENERGY_KEYWORDS):
        return "energy"
    if any(k in text for k in TRAVEL_KEYWORDS):
        return "travel"
    return "general"


@dataclass
class CompanyResult:
    direct: bool
    department: str
    response: Any = None
    tickets: list = field(default_factory=list)
    plan: Optional[dict] = None
    error: Optional[dict] = None


class CompanyOrchestrator:
    def __init__(self, emit=None):
        self._emit = emit

    def handle(
        self,
        *,
        user_id: str,
        message: str,
        conversation_id: str,
        adapter: Any,
        run_id: Optional[str] = None,
        trace: Any = None,
        resolved_department: Optional[str] = None,
    ) -> CompanyResult:
        # Delegated turns have already been routed with their conversation and
        # current task. Classifying a terse reply again can drop the selected handler.
        if resolved_department is not None and resolved_department not in ("travel", "energy"):
            raise ValueError("unsupported resolved department")
        dept = resolved_department or classify_department(message)
        if dept == "general":
            return CompanyResult(direct=True, department="general")

        run_id = run_id or "run_" + uuid.uuid4().hex[:12]
        ctx = events.emitter(self._emit) if self._emit is not None else nullcontext()
        with ctx:
            board = TicketBoard(run_id, emit=lambda k, p: events.emit(k, p))
            steps = PLAN_STEPS[dept]
            token_caps = ROLE_TOKEN_CAPS.get(dept, {})
            suppress_plan = bool(getattr(adapter, "suppress_plan", False))
            if not suppress_plan:
                events.emit(EVENT_PLAN, plan_payload(dept, steps, version=1))
            lead = board.open(
                department=dept,
                role="lead",
                goal=message,
                budget={"tokens": token_caps.get("presenter", 1200)},
            )
            board.start(lead.ticket_id)
            result: dict = {}
            error: Optional[dict] = None
            try:
                raw = adapter.run(
                    board=board,
                    lead=lead,
                    message=message,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    scope=lambda role, inputs, **kw: scoped_context(
                        role, inputs, department=dept, **kw
                    ),
                    policy=policy_module,
                    token_caps=token_caps,
                )
                result = raw if isinstance(raw, dict) else {"response": raw}
                if result.get("status") == "blocked":
                    code = result.get("error_code") or "BLOCKED"
                    summary = result.get("summary", "") or ""
                    board.block(lead.ticket_id, code, summary)
                    error = {"code": code, "message": summary or code}
                else:
                    board.finish(
                        lead.ticket_id,
                        summary=result.get("summary", "") or "",
                        evidence_refs=result.get("evidence_refs") or (),
                        artifact_refs=result.get("artifact_refs") or (),
                        status="done",
                    )
            except Exception as exc:
                try:
                    board.finish(
                        lead.ticket_id,
                        summary="",
                        status="failed",
                        error={"code": "INTERNAL", "message": type(exc).__name__},
                    )
                except Exception:
                    pass
                error = {"code": "INTERNAL", "message": type(exc).__name__}
                result = {}

            final_plan = None
            if not suppress_plan:
                step_statuses = _compute_step_statuses(board, dept, steps)
                final_plan = plan_payload(dept, steps, statuses=step_statuses, version=2)
                events.emit(EVENT_PLAN, final_plan)
            return CompanyResult(
                direct=False,
                department=dept,
                response=result.get("response"),
                tickets=board.tree(),
                plan=final_plan,
                error=error,
            )


def _compute_step_statuses(board: TicketBoard, department: str, steps: tuple[str, ...]) -> dict[str, str]:
    items = board.tree()
    statuses: dict[str, str] = {}
    for step in steps:
        tickets = [
            t for t in items
            if t["department"] == department and t["role"] == step
        ]
        if tickets and all(t["status"] == "done" for t in tickets):
            statuses[step] = "done"
        elif any(t["status"] == "running" for t in tickets):
            statuses[step] = "running"
        elif any(t["status"] in ("blocked", "failed") for t in tickets):
            statuses[step] = "blocked"
        else:
            statuses[step] = "pending"
    return statuses
