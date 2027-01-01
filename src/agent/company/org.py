"""Organization contracts: departments, roles, plan steps, ticket dataclass."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

DEPARTMENTS = ("travel", "energy", "shared")

ROLES = {
    "travel": ("intake", "verify_places", "routes", "carbon_cost", "reviewer", "presenter"),
    "energy": ("intake", "estimate", "candidates", "reviewer", "weekly", "presenter"),
    "shared": ("knowledge", "memory", "compliance", "qa", "report"),
}

PLAN_STEPS = {
    "travel": ("intake", "verify_places", "routes", "carbon_cost", "reviewer", "presenter"),
    "energy": ("intake", "estimate", "candidates", "reviewer", "weekly", "presenter"),
}

STEP_TITLES = {
    "intake": "资料收集与澄清",
    "verify_places": "地点核验与消歧",
    "routes": "路线与天气核验",
    "carbon_cost": "碳排与费用对比",
    "reviewer": "方案审校",
    "presenter": "方案呈现",
    "estimate": "用量与估算",
    "candidates": "行动候选",
    "weekly": "周计划与追踪",
}

TICKET_STATUSES = ("open", "running", "blocked", "done", "failed", "cancelled")


@dataclass
class Ticket:
    ticket_id: str
    run_id: str
    parent_id: Optional[str]
    department: str
    role: str
    goal: str = ""
    constraints_version: int = 1
    inputs: dict = field(default_factory=dict)
    budget: dict = field(default_factory=dict)
    status: str = "open"
    summary: str = ""
    evidence_refs: list = field(default_factory=list)
    artifact_refs: list = field(default_factory=list)
    error: Optional[dict] = None
    version: int = 1
    started_at: Optional[float] = None
    finished_at: Optional[float] = None

    def event(self) -> dict[str, Any]:
        elapsed_ms: Optional[float] = None
        if self.started_at is not None and self.finished_at is not None:
            elapsed_ms = round((self.finished_at - self.started_at) * 1000, 1)
        return {
            "ticket_id": self.ticket_id,
            "parent_id": self.parent_id,
            "department": self.department,
            "role": self.role,
            "status": self.status,
            "version": self.version,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_ms": elapsed_ms,
            "summary": self.summary,
            "evidence_refs": list(self.evidence_refs),
            "artifact_refs": list(self.artifact_refs),
            "error": self.error,
        }
