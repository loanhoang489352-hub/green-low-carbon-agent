"""Ticket board: ticket lifecycle state machine per run."""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

from .org import DEPARTMENTS, ROLES, TICKET_STATUSES, Ticket

TERMINAL_STATUSES = ("done", "failed", "cancelled")
SUMMARY_MAX = 200


class TicketBoard:
    def __init__(self, run_id: str, emit: Optional[Callable[[str, dict], Any]] = None):
        self.run_id = run_id
        self._emit_fn = emit
        self._tickets: dict[str, Ticket] = {}
        self._counter = 0

    def _emit(self, kind: str, payload: dict) -> None:
        if self._emit_fn is None:
            return
        try:
            self._emit_fn(kind, payload)
        except Exception:
            pass

    def _require(self, ticket_id: str) -> Ticket:
        ticket = self._tickets.get(ticket_id)
        if ticket is None:
            raise ValueError(f"unknown ticket: {ticket_id}")
        return ticket

    def open(
        self,
        *,
        department: str,
        role: str,
        parent_id: Optional[str] = None,
        goal: str = "",
        inputs: Optional[dict] = None,
        budget: Optional[dict] = None,
        constraints_version: int = 1,
    ) -> Ticket:
        if department not in DEPARTMENTS:
            raise ValueError(f"unknown department: {department}")
        if role != "lead" and role not in ROLES.get(department, ()):
            raise ValueError(f"unknown role {role!r} for department {department!r}")
        if parent_id is not None and parent_id not in self._tickets:
            raise ValueError(f"unknown parent ticket: {parent_id}")
        self._counter += 1
        ticket_id = f"t{self._counter}"
        ticket = Ticket(
            ticket_id=ticket_id,
            run_id=self.run_id,
            parent_id=parent_id,
            department=department,
            role=role,
            goal=str(goal or "")[:SUMMARY_MAX],
            constraints_version=constraints_version,
            inputs=dict(inputs or {}),
            budget=dict(budget or {}),
            status="open",
            version=1,
        )
        self._tickets[ticket_id] = ticket
        self._emit("item", ticket.event())
        return ticket

    def start(self, ticket_id: str) -> Ticket:
        ticket = self._require(ticket_id)
        if ticket.status != "open":
            raise ValueError(f"illegal start from {ticket.status}")
        ticket.status = "running"
        ticket.started_at = time.time()
        ticket.version += 1
        self._emit("item", ticket.event())
        return ticket

    def finish(
        self,
        ticket_id: str,
        *,
        summary: str = "",
        evidence_refs=(),  # type: ignore[assignment]
        artifact_refs=(),  # type: ignore[assignment]
        status: str = "done",
        error: Optional[dict] = None,
    ) -> Ticket:
        ticket = self._require(ticket_id)
        if status not in ("done", "failed"):
            raise ValueError(f"illegal finish status: {status}")
        if ticket.status not in ("open", "running"):
            raise ValueError(f"illegal finish from {ticket.status}")
        ticket.status = status
        ticket.summary = str(summary or "")[:SUMMARY_MAX]
        ticket.evidence_refs = list(evidence_refs or ())
        ticket.artifact_refs = list(artifact_refs or ())
        ticket.error = error
        ticket.finished_at = time.time()
        ticket.version += 1
        self._emit("item", ticket.event())
        return ticket

    def block(self, ticket_id: str, reason_code: str, summary: str = "") -> Ticket:
        ticket = self._require(ticket_id)
        if ticket.status not in ("open", "running"):
            raise ValueError(f"illegal block from {ticket.status}")
        ticket.status = "blocked"
        ticket.error = {"code": reason_code, "message": summary or reason_code}
        if summary:
            ticket.summary = str(summary)[:SUMMARY_MAX]
        ticket.finished_at = time.time()
        ticket.version += 1
        self._emit("item", ticket.event())
        return ticket

    def cancel_all(self) -> int:
        count = 0
        for ticket in self._tickets.values():
            if ticket.status in ("open", "running"):
                ticket.status = "cancelled"
                ticket.finished_at = time.time()
                ticket.version += 1
                self._emit("item", ticket.event())
                count += 1
        return count

    def get(self, ticket_id: str) -> Optional[Ticket]:
        return self._tickets.get(ticket_id)

    def tree(self) -> list[dict]:
        return [ticket.event() for ticket in self._tickets.values()]

    def summary(self) -> dict[str, Any]:
        by_status = {status: 0 for status in TICKET_STATUSES}
        for ticket in self._tickets.values():
            by_status[ticket.status] = by_status.get(ticket.status, 0) + 1
        return {
            "run_id": self.run_id,
            "total": len(self._tickets),
            "by_status": by_status,
            "tickets": self.tree(),
        }
