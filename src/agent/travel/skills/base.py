"""Base contracts for composable green low-carbon travel skills."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Any, Callable, Dict, List, Optional, Tuple


@dataclass
class SkillOutcome:
    """Structured execution receipt emitted by each TravelSkill."""

    skill_name: str
    status: str  # "ok" | "skipped" | "degraded" | "error"
    summary: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    latency_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class TravelHarnessContext:
    """Shared, scoped mutable turn state carried through the TravelHarness DAG.

    External state persistence remains strictly owned by the owning turn / services.
    """

    user_id: str
    conversation_id: str
    message: str
    trace: Any = None
    cancel_event: Any = None
    wiki_context: Any = None
    user_city: Optional[str] = None
    user_location: Optional[Dict[str, Any]] = None
    commute_mode: Optional[str] = None
    dialogue_state: Dict[str, Any] = field(default_factory=dict)
    request: Any = None
    request_kind: str = "route"  # "route" | "itinerary" | "local_replan"
    stage: str = "准备"

    # Injected service delegates (never hidden globals, 100% testable in isolation)
    route_runner: Optional[Callable[["TravelHarnessContext"], Any]] = None
    itinerary_runner: Optional[Callable[["TravelHarnessContext"], Any]] = None
    local_replan_fn: Optional[Callable[["TravelHarnessContext"], Any]] = None
    belief_store: Any = None
    exposure_ledger: Any = None

    # Outputs accumulated across the multi-skill DAG
    belief_projection: Any = None
    response: Any = None
    tool_result: Optional[Dict[str, Any]] = None
    carbon_audit: Optional[Dict[str, Any]] = None
    exposure_decision_id: Optional[str] = None
    behavior_scaffold: Optional[Dict[str, Any]] = None
    local_replan_summary: Optional[Dict[str, Any]] = None

    # Harness telemetry
    skill_outcomes: List[SkillOutcome] = field(default_factory=list)
    degraded_skills: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def excluded_modes(self) -> set[str]:
        proj = self.belief_projection
        if proj is None:
            return set()
        raw = getattr(proj, "excluded_targets", None)
        if raw is None and isinstance(proj, dict):
            raw = proj.get("excluded_targets")
        return {str(x) for x in (raw or []) if x}


def resolve_travel_stage(ctx: "TravelHarnessContext") -> str:
    """Single authoritative lifecycle resolver: 'intake' | 'choosing' | 'confirmed'."""
    resp = ctx.response
    data = ctx.tool_result if isinstance(ctx.tool_result, dict) else (
        getattr(resp, "tool_result", None) if resp is not None else None
    )
    if resp is None or not isinstance(data, dict) or not data:
        return "intake"
    if data.get("error") or data.get("error_category") or data.get("error_code") or data.get("missing_fields"):
        return "intake"
    if data.get("request_kind") == "itinerary" or isinstance(data.get("itinerary"), dict):
        it = data.get("itinerary") if isinstance(data.get("itinerary"), dict) else {}
        if not it.get("days") or it.get("choice_stage") == "missing":
            return "intake"
        if it.get("choice_stage"):
            return "choosing"
        try:
            from agent.travel.selection import first_pending_stop
            if first_pending_stop(it):
                return "choosing"
        except Exception:
            pass
        if it.get("hotel_choice_required") and not (it.get("selected_hotel") or {}).get("id"):
            return "choosing"
        if getattr(resp, "_public_plan_final", None) is False:
            return "choosing"
        cov = it.get("coverage") or {}
        if isinstance(cov, dict) and cov.get("partial") is True:
            return "choosing"
        return "confirmed"
    routes = data.get("routes")
    if not isinstance(routes, list) or not routes:
        return "intake"
    explicit = data.get("travel_stage")
    if explicit in ("intake", "choosing", "confirmed"):
        return explicit
    return "confirmed"


class TravelSkill(ABC):
    """Composable travel domain skill contract managed by TravelHarness."""

    name: str = ""
    version: str = "1.0.0"
    role: str = "enrichment"  # "critical" | "enrichment"
    summary: str = ""
    capabilities: Tuple[str, ...] = ()
    idempotent: bool = True

    def can_run(self, ctx: TravelHarnessContext) -> bool:
        """Return True when prerequisites are met for this skill to execute."""
        return True

    @abstractmethod
    def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
        """Execute this skill against the scoped TravelHarnessContext."""
        raise NotImplementedError

    def spec_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "role": self.role,
            "summary": self.summary,
            "capabilities": list(self.capabilities),
            "idempotent": self.idempotent,
        }
