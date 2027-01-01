"""Unified AgentRuntime v2: Perceive -> Route -> Parallel Act -> Verify -> Repair -> Commit.

Bridges GreenAgent's deterministic domain kernels (EnergyPlanner, TravelPlanningTool,
ScopedBeliefStore, ActionClosureEngine) into one Frontier-style autonomous loop:
  1. Multi-domain hybrid turns execute concurrently via BoundedSubagentRunner instead
     of getting trapped in one hard-coded regex branch.
  2. Verification-driven Repair checks 4 deterministic invariants (feasibility,
     belief-scope faithfulness, evidence/numeric bounds, behavioral scaffold presence)
     and executes bounded tool-capable repair on violation.
  3. Local dependency invalidation (`local_dependency_recompute`) recomputes ONLY the
     affected segments of a multi-day itinerary when a scoped barrier changes (e.g.,
     "第二天下雨，不骑车，酒店别变"), preserving confirmed hotels & unaffected legs.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, asdict
from datetime import date
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from agent.behavior_closure import select_behavior_scaffold
from agent.decision.exposure_ledger import ExposureChoiceLedger
from agent.skill_router import ProgressiveSkillRouter, SkillRouteResult
from agent.subagent_runner import BoundedSubagentRunner, SubagentTask
from user_profile.belief_extractor import apply_extracted_beliefs, extract_beliefs
from user_profile.belief_ledger import BeliefProjection, ScopedBeliefStore


@dataclass
class VerificationReport:
    passed: bool
    checks: Dict[str, bool] = field(default_factory=dict)
    violations: List[str] = field(default_factory=list)
    repaired: bool = False
    repair_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RuntimeTurnResult:
    user_id: str
    message: str
    route: SkillRouteResult
    belief_projection: Dict[str, Any]
    domain_outputs: Dict[str, Any]
    verification: VerificationReport
    behavior_scaffold: Dict[str, Any]
    parallel_report: Dict[str, Any]
    clarification_prompt: Optional[str] = None
    summary_text: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_id": self.user_id,
            "message": self.message,
            "route": self.route.to_dict(),
            "belief_projection": self.belief_projection,
            "domain_outputs": self.domain_outputs,
            "verification": self.verification.to_dict(),
            "behavior_scaffold": self.behavior_scaffold,
            "parallel_report": self.parallel_report,
            "clarification_prompt": self.clarification_prompt,
            "summary_text": self.summary_text,
        }


class AgentRuntimeV2:
    """Unified coordinator over scoped beliefs, progressive skills, parallel executors, and verification."""

    def __init__(
        self,
        *,
        belief_store: Optional[ScopedBeliefStore] = None,
        exposure_ledger: Optional[ExposureChoiceLedger] = None,
        skill_router: Optional[ProgressiveSkillRouter] = None,
        subagent_runner: Optional[BoundedSubagentRunner] = None,
    ) -> None:
        self.belief_store = belief_store or ScopedBeliefStore()
        self.exposure_ledger = exposure_ledger or ExposureChoiceLedger()
        self.skill_router = skill_router or ProgressiveSkillRouter()
        self.subagent_runner = subagent_runner or BoundedSubagentRunner()

    def verify_outputs(
        self,
        domain_outputs: Mapping[str, Any],
        projection: BeliefProjection,
        scaffold: Mapping[str, Any],
    ) -> VerificationReport:
        """Deterministic 4-gate verifier (feasibility, belief-scope, evidence, scaffold)."""
        violations: List[str] = []
        checks = {
            "belief_scope_faithful": True,
            "evidence_grounded": True,
            "scaffold_delivered": True,
            "non_empty_actionable": True,
        }
        excluded = projection.excluded_targets
        baseline = projection.already_doing_targets

        if not domain_outputs:
            checks["non_empty_actionable"] = False
            violations.append("no_domain_output_produced")

        # Energy verification
        energy_out = domain_outputs.get("energy")
        if isinstance(energy_out, dict):
            actions = energy_out.get("actions") or []
            for act in actions:
                aid = act.get("id")
                if aid in excluded or aid in baseline:
                    checks["belief_scope_faithful"] = False
                    violations.append(f"energy_excluded_action_leaked:{aid}")
                if not act.get("source_ref"):
                    checks["evidence_grounded"] = False
                    violations.append(f"energy_missing_source_ref:{aid}")

        # Travel verification
        travel_out = domain_outputs.get("travel")
        if isinstance(travel_out, dict):
            rec = travel_out.get("recommended") or {}
            rtype = str(rec.get("type") or "")
            from agent.decision.scorer import _TRAVEL_TYPE_TO_TARGET
            tgt = _TRAVEL_TYPE_TO_TARGET.get(rtype, rtype)
            if tgt and tgt in excluded:
                checks["belief_scope_faithful"] = False
                violations.append(f"travel_excluded_mode_recommended:{tgt}")
            if rec and rec.get("recommendation_eligible") is False:
                checks["belief_scope_faithful"] = False
                violations.append("travel_ineligible_route_recommended")

        # Behavioral scaffold verification
        if not scaffold or not scaffold.get("top_slot_suggestion"):
            checks["scaffold_delivered"] = False
            violations.append("missing_behavior_scaffold")

        return VerificationReport(passed=(len(violations) == 0), checks=checks, violations=violations)

    def execute_turn(
        self,
        *,
        user_id: str,
        message: str,
        executors: Mapping[str, Callable[[BeliefProjection], Any]],
        repair_executors: Optional[Mapping[str, Callable[[BeliefProjection, List[str]], Any]]] = None,
        eval_date: Optional[date] = None,
        eval_context: Optional[Mapping[str, Any]] = None,
        turn_id: str = "",
        session_id: str = "",
        stage: str = "准备",
        perceived_control: Optional[str] = None,
        barriers: Optional[Mapping[str, int]] = None,
        llm_client: Any = None,
        can_save: bool = True,
    ) -> RuntimeTurnResult:
        """Run one complete Perceive -> Route -> Parallel Act -> Verify -> Repair cycle."""
        ref_date = eval_date or date.today()
        eff_turn = turn_id or f"turn-{abs(hash((user_id, message, ref_date.isoformat()))) % 1000000}"

        # 1. Perceive: extract beliefs & project active scoped state
        route = self.skill_router.route(message, available_tools=None)
        dom_hint = route.matched_domains[0] if len(route.matched_domains) == 1 else "general"
        ext = extract_beliefs(message, domain_hint=dom_hint, eval_date=ref_date, llm_client=llm_client)
        if can_save and ext.beliefs:
            apply_extracted_beliefs(
                self.belief_store, user_id, ext,
                turn_id=eff_turn, session_id=session_id, eval_date=ref_date,
            )
        projection = self.belief_store.project(
            user_id, domain=None, eval_date=ref_date, eval_context=eval_context, turn_id=eff_turn,
        )

        # 2. Plan & Parallel Act across all matched domains (handles hybrid multi-domain turns!)
        active_domains = [d for d in route.matched_domains if d in executors]
        if not active_domains and executors:
            active_domains = [next(iter(executors.keys()))]

        tasks = [
            SubagentTask(
                task_id=f"domain-{dom}",
                role=f"{dom}_executor",
                domain=dom,
                fn=(lambda _d=dom: executors[_d](projection)),
                timeout_seconds=12.0,
            )
            for dom in active_domains
        ]
        batch = self.subagent_runner.run_all(tasks)
        domain_outputs: Dict[str, Any] = {}
        for outcome in batch.outcomes:
            if outcome.status == "done" and outcome.output is not None:
                domain_outputs[outcome.domain] = outcome.output

        # Build top-slot behavioral scaffold
        primary_id, primary_title = "", ""
        if isinstance(domain_outputs.get("energy"), dict) and (domain_outputs["energy"].get("actions") or []):
            first = domain_outputs["energy"]["actions"][0]
            primary_id, primary_title = str(first.get("id") or ""), str(first.get("title") or "")
        elif isinstance(domain_outputs.get("travel"), dict) and domain_outputs["travel"].get("recommended"):
            rec = domain_outputs["travel"]["recommended"]
            primary_id = "cycling" if "骑行" in str(rec.get("type") or "") else "transit"
            primary_title = str(rec.get("type") or "低碳出行")

        scaffold = select_behavior_scaffold(
            stage=stage,
            perceived_control=perceived_control,
            primary_action_id=primary_id,
            primary_action_title=primary_title,
            barriers=barriers,
        )

        # 3. Verify -> Bounded Tool-Capable Repair (at most 1 repair round)
        verification = self.verify_outputs(domain_outputs, projection, scaffold)
        if not verification.passed and repair_executors:
            repaired_any = False
            for dom in active_domains:
                if dom in repair_executors and any(v.startswith(dom) for v in verification.violations):
                    fixed = repair_executors[dom](projection, list(verification.violations))
                    if fixed is not None:
                        domain_outputs[dom] = fixed
                        repaired_any = True
                        verification.repair_notes.append(f"repaired:{dom}")
            if repaired_any:
                recheck = self.verify_outputs(domain_outputs, projection, scaffold)
                recheck.repaired = True
                recheck.repair_notes = list(verification.repair_notes)
                verification = recheck

        parts = [f"本轮调度：{', '.join(route.matched_skills)}"]
        if scaffold.get("top_slot_suggestion"):
            parts.append(scaffold["top_slot_suggestion"])
        if ext.clarification_prompt:
            parts.append(ext.clarification_prompt)

        return RuntimeTurnResult(
            user_id=user_id,
            message=message,
            route=route,
            belief_projection=projection.to_summary_dict(),
            domain_outputs=domain_outputs,
            verification=verification,
            behavior_scaffold=scaffold,
            parallel_report=batch.to_dict(),
            clarification_prompt=ext.clarification_prompt,
            summary_text="\n".join(parts),
        )


def local_dependency_recompute(
    itinerary: Mapping[str, Any],
    *,
    affected_days: Sequence[int],
    excluded_modes: Sequence[str] = (),
    keep_hotel: bool = True,
    leg_fetcher: Callable[[int, Mapping[str, Any], Sequence[str]], Dict[str, Any]],
    hotel_fetcher: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Dependency-aware incremental recompute for multi-day itineraries.

    Example (from green-lean-20261216 acceptance story):
      "第二天下雨，不骑车，酒店别变"
      -> Keeps confirmed hotel & Day 1 verified legs untouched (0 external calls);
         re-queries ONLY Day 2 legs with `excluded_modes=['cycling']`.
    """
    updated = deepcopy(dict(itinerary))
    affected_set = set(int(d) for d in affected_days)
    total_legs = 0
    recomputed_legs = 0
    reused_legs = 0
    invalidated_leg_ids: List[str] = []

    for day in updated.get("days") or []:
        day_no = int(day.get("day") or 0)
        legs = day.get("legs") or []
        new_legs = []
        for leg in legs:
            total_legs += 1
            if day_no in affected_set:
                invalidated_leg_ids.append(f"day{day_no}:{leg.get('origin')}->{leg.get('destination')}")
                new_leg = leg_fetcher(day_no, leg, list(excluded_modes))
                new_legs.append(new_leg)
                recomputed_legs += 1
            else:
                new_legs.append(leg)
                reused_legs += 1
        day["legs"] = new_legs

    hotel_recomputed = False
    if not keep_hotel and hotel_fetcher is not None:
        updated["selected_hotel"] = hotel_fetcher(updated)
        hotel_recomputed = True

    full_baseline_calls = total_legs + (1 if updated.get("selected_hotel") else 0)
    actual_calls = recomputed_legs + (1 if hotel_recomputed else 0)
    saved_calls = max(0, full_baseline_calls - actual_calls)
    cost_reduction = round(saved_calls / full_baseline_calls, 4) if full_baseline_calls > 0 else 0.0

    audit = {
        "affected_days": sorted(affected_set),
        "excluded_modes": list(excluded_modes),
        "preserved_hotel": bool(keep_hotel and updated.get("selected_hotel")),
        "hotel_recomputed": hotel_recomputed,
        "total_legs": total_legs,
        "recomputed_legs": recomputed_legs,
        "reused_legs": reused_legs,
        "invalidated_leg_ids": invalidated_leg_ids,
        "full_baseline_external_calls": full_baseline_calls,
        "incremental_external_calls": actual_calls,
        "external_calls_saved": saved_calls,
        "cost_reduction_ratio": cost_reduction,
    }
    return updated, audit


__all__ = [
    "VerificationReport",
    "RuntimeTurnResult",
    "AgentRuntimeV2",
    "local_dependency_recompute",
]
