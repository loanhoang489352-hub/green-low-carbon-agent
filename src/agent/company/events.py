"""Event payload builders and contextvar emitter."""
from __future__ import annotations

import contextvars
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Optional, Sequence

EVENT_ITEM = "item"
EVENT_PLAN = "plan"
EVENT_APPROVAL = "approval"
EVENT_ARTIFACT = "artifact"

PLAN_STATUSES = ("pending", "running", "done", "blocked")

_EMITTER: contextvars.ContextVar[Optional[Callable[[str, dict], Any]]] = contextvars.ContextVar(
    "company_emitter", default=None
)


def set_emitter(fn: Optional[Callable[[str, dict], Any]]) -> None:
    _EMITTER.set(fn)


def emit(kind: str, payload: dict) -> dict:
    fn = _EMITTER.get()
    if fn is not None:
        try:
            fn(kind, payload)
        except Exception:
            pass
    return payload


@contextmanager
def emitter(fn: Optional[Callable[[str, dict], Any]]) -> Iterator[Optional[Callable[[str, dict], Any]]]:
    token = _EMITTER.set(fn)
    try:
        yield fn
    finally:
        _EMITTER.reset(token)


def item_payload(ticket) -> dict:
    return ticket.event()


def plan_payload(department: str, steps: Sequence[str], statuses: Optional[dict] = None, version: int = 1) -> dict:
    statuses = statuses or {}
    out = []
    for step in steps:
        status = statuses.get(step, "pending")
        if status not in PLAN_STATUSES:
            status = "pending"
        out.append({
            "id": step,
            "title": _step_title(step),
            "status": status,
        })
    return {"version": version, "department": department, "steps": out}


def approval_payload(
    action: str,
    target: str,
    data_scope: Any,
    status: str = "requested",
    expires_at: Optional[float] = None,
    approval_id: Optional[str] = None,
) -> dict:
    return {
        "approval_id": approval_id or "ap_" + uuid.uuid4().hex[:8],
        "action": action,
        "target": target,
        "data_scope": data_scope,
        "status": status,
        "expires_at": expires_at,
    }


def artifact_payload(
    artifact_id: str,
    artifact_type: str,
    version: int,
    ref: str,
    sha256: Optional[str] = None,
) -> dict:
    return {
        "artifact_id": artifact_id,
        "type": artifact_type,
        "version": version,
        "ref": ref,
        "sha256": sha256,
        "status": "ready",
    }


def _step_title(step: str) -> str:
    from .org import STEP_TITLES

    return STEP_TITLES.get(step, step)
