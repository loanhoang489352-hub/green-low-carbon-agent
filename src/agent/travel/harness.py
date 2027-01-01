"""Deterministic Travel Harness Shell wrapping multi-skill low-carbon travel orchestration.

Guarantees end-to-end stability even when individual enrichment skills fail, upstream
providers emit weather-unsafe or excluded modes, or carbon evidence is missing:
  1. Pre-Flight Admission Guard: RunContext ownership, cancel_event, budget checks.
  2. Controlled DAG Planner: composes minimal skill sequence; mandatory audit & delivery
     gates can never be skipped even when model-guided hints are supplied.
  3. Per-Skill Isolation Sandbox: latency tracking, critical fail-closed vs enrichment
     graceful degradation with explicit `degraded_skills` audit trail.
  4. 6-Gate Deterministic Verifier (G1..G6): evidence integrity, weather & scoped-belief
     safety, carbon boundary honesty, privacy & ownership, ranking consistency, delivery.
  5. Bounded Deterministic Self-Healing Loop (<=2 passes): repairs violations strictly
     from already-verified observations (zero fabrication of routes or carbon numbers).
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
import logging
import os
import time
from typing import Any, Dict, List, Optional, Sequence

from agent.behavior_closure import select_behavior_scaffold
from agent.provider_runtime import RUN_STOP_ERRORS
from agent.run_context import checkpoint_current_run, current_run
from agent.trace import JobCancelled
from agent.travel.itinerary_plan_check import check_itinerary
from agent.travel.plan_check import _bad_weather, check_plan
from agent.travel.skills.base import SkillOutcome, TravelHarnessContext, TravelSkill, resolve_travel_stage
from agent.travel.skills.catalog import (
    _ZERO_EMISSION_MODES,
    _is_mode_excluded,
    _iter_all_routes,
    _route_target,
    render_verified_travel_html_report,
)
from agent.travel.skills.registry import TravelSkillRegistry, default_travel_skill_registry

_log = logging.getLogger("agent.travel.harness")

_PASSTHROUGH_ERRORS = tuple(RUN_STOP_ERRORS) + (JobCancelled,)


@dataclass(frozen=True)
class HarnessGateResult:
    gate: str
    passed: bool
    problems: tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {"gate": self.gate, "passed": self.passed, "problems": list(self.problems)}


@dataclass
class HarnessVerification:
    passed: bool
    gates: List[HarnessGateResult] = field(default_factory=list)
    violations: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "gates": [g.to_dict() for g in self.gates],
            "violations": list(self.violations),
        }


@dataclass
class HarnessReport:
    schema_version: int = 1
    mode: str = "multi_skill_harness"
    request_kind: str = "route"
    planned_skills: List[str] = field(default_factory=list)
    executed_skills: List[str] = field(default_factory=list)
    degraded_skills: List[str] = field(default_factory=list)
    skill_timings_ms: Dict[str, float] = field(default_factory=dict)
    gates_passed: bool = True
    gates: Dict[str, bool] = field(default_factory=dict)
    violations: List[str] = field(default_factory=list)
    repairs_applied: List[str] = field(default_factory=list)
    repair_passes: int = 0
    total_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class TravelSkillPlanner:
    """Deterministic DAG composer with strict mandatory-gate locking."""

    MANDATORY_AUDIT = "travel_carbon_audit"
    MANDATORY_PRESENTER = "travel_delivery_presenter"

    def __init__(self, registry: TravelSkillRegistry) -> None:
        self.registry = registry

    def plan(
        self,
        ctx: TravelHarnessContext,
        *,
        model_hints: Optional[Sequence[str]] = None,
    ) -> List[str]:
        if ctx.request_kind in ("itinerary", "local_replan"):
            base = [
                "travel_itinerary_orchestrator",
                "travel_carbon_audit",
                "travel_behavior_closure",
                "travel_delivery_presenter",
            ]
        else:
            base = [
                "travel_route_acquisition",
                "travel_carbon_audit",
                "travel_preference_ranker",
                "travel_behavior_closure",
                "travel_delivery_presenter",
            ]

        if model_hints:
            # Allow whitelisted ordering/additions ONLY among registered skills,
            # while locking critical acquisition + mandatory audit + presenter!
            allowed = set(self.registry.names())
            chosen: List[str] = []
            # Acquisition always first
            acq = base[0]
            chosen.append(acq)
            for name in model_hints:
                if name in allowed and name not in chosen and name not in (
                    "travel_intent_intake",
                    self.MANDATORY_PRESENTER,
                ):
                    chosen.append(name)
            for req in base[1:]:
                if req not in chosen:
                    chosen.append(req)
            # Ensure presenter is strictly last
            if self.MANDATORY_PRESENTER in chosen:
                chosen.remove(self.MANDATORY_PRESENTER)
                chosen.append(self.MANDATORY_PRESENTER)
            return chosen

        return [s for s in base if self.registry.get(s) is not None]


def _eligible_route_indexes(data: Dict[str, Any], excluded: set[str]) -> List[int]:
    plan = check_plan(data)
    routes = data.get("routes") or []
    return [
        idx
        for idx in plan.eligible_indexes
        if idx < len(routes) and not _is_mode_excluded(routes[idx], excluded)
    ]


class TravelHarnessVerifier:
    """6-gate deterministic post-execution stability verifier."""

    def verify(self, ctx: TravelHarnessContext) -> HarnessVerification:
        gates: List[HarnessGateResult] = []
        all_violations: List[str] = []
        data = ctx.tool_result if isinstance(ctx.tool_result, dict) else None
        excluded = ctx.excluded_modes()

        # G1: Evidence integrity (route check_plan / itinerary check_itinerary)
        g1_problems: List[str] = []
        if data and isinstance(data.get("routes"), list) and data.get("routes"):
            pcheck = check_plan(data)
            for prob in pcheck.problems:
                if prob in ("recommendation_not_observed", "recommendation_ineligible", "recommendation_missing"):
                    g1_problems.append(prob)
        elif data and isinstance(data.get("itinerary"), dict):
            it_check = check_itinerary(
                ctx.dialogue_state.get("task") or {},
                ctx.dialogue_state.get("model") or {},
                data["itinerary"],
            )
            g1_problems.extend(it_check.problems)
        gates.append(HarnessGateResult("G1_evidence_integrity", not g1_problems, tuple(g1_problems)))
        all_violations.extend(g1_problems)

        # G2: Weather safety, short-walk <=0.5km cycling guard, and ScopedBeliefStore exclusion
        g2_problems: List[str] = []
        if data and isinstance(data.get("recommended"), dict):
            rec = data["recommended"]
            if _bad_weather(data, rec):
                g2_problems.append(f"weather_unsafe_recommendation:{rec.get('type')}")
            if _is_mode_excluded(rec, excluded):
                g2_problems.append(f"excluded_mode_recommended:{_route_target(rec)}")
            routes = data.get("routes") or []
            short_walk = any(
                isinstance(r, dict)
                and r.get("type") == "步行"
                and isinstance(r.get("distance_km"), (int, float))
                and 0 < r["distance_km"] <= 0.5
                and r.get("recommendation_eligible") is not False
                for r in routes
            )
            if short_walk and rec.get("type") == "骑行":
                g2_problems.append("short_walk_cycling_recommended")
        gates.append(HarnessGateResult("G2_weather_and_scope_safety", not g2_problems, tuple(g2_problems)))
        all_violations.extend(g2_problems)

        # G3: Carbon boundary honesty (zero fabricated 0 kg on motorized modes)
        g3_problems: List[str] = []
        for route in _iter_all_routes(data):
            rtype = str(route.get("type") or route.get("mode") or "?")
            ckg = route.get("carbon_kg")
            dist = route.get("distance_km")
            if (
                isinstance(ckg, (int, float))
                and not isinstance(ckg, bool)
                and ckg == 0
                and rtype not in _ZERO_EMISSION_MODES
                and isinstance(dist, (int, float))
                and dist > 0
            ):
                g3_problems.append(f"fabricated_zero_carbon:{rtype}")
        gates.append(HarnessGateResult("G3_carbon_boundary_honesty", not g3_problems, tuple(g3_problems)))
        all_violations.extend(g3_problems)

        # G4: Privacy & ownership
        g4_problems: List[str] = []
        run = current_run()
        if run is not None:
            if run.user_id != str(ctx.user_id) or (
                ctx.conversation_id and run.conversation_id and run.conversation_id != str(ctx.conversation_id)
            ):
                g4_problems.append("run_ownership_mismatch")
        gates.append(HarnessGateResult("G4_privacy_and_ownership", not g4_problems, tuple(g4_problems)))
        all_violations.extend(g4_problems)

        # G5: Ranking consistency within eligible pool
        g5_problems: List[str] = []
        if data and isinstance(data.get("routes"), list) and data.get("routes"):
            routes = data["routes"]
            eligible_idxs = _eligible_route_indexes(data, excluded)
            rec = data.get("recommended")
            rec_idx = next((i for i, r in enumerate(routes) if r is rec), None)
            if rec_idx is None and isinstance(rec, dict):
                rec_idx = next((i for i, r in enumerate(routes) if r == rec), None)
            if 'confirmed_index' in ctx.dialogue_state:
                if rec_idx != ctx.dialogue_state['confirmed_index'] or rec_idx not in eligible_idxs:
                    g5_problems.append("selected_route_mismatch")
            elif rec_idx is not None and rec_idx in eligible_idxs:
                scored = [routes[i].get("score") for i in eligible_idxs]
                if all(isinstance(s, (int, float)) and not isinstance(s, bool) for s in scored):
                    best = max(scored)
                    if float(routes[rec_idx]["score"]) + 1e-9 < float(best):
                        g5_problems.append("recommendation_not_highest_scored")
        gates.append(HarnessGateResult("G5_ranking_consistency", not g5_problems, tuple(g5_problems)))
        all_violations.extend(g5_problems)

        # G6: Delivery completeness (behavior_scaffold required ONLY on confirmed deliverables!)
        g6_problems: List[str] = []
        resp = ctx.response
        stage = resolve_travel_stage(ctx)
        if resp is None:
            g6_problems.append("missing_response")
        else:
            msg = getattr(resp, "message", None)
            if not isinstance(msg, str) or not msg.strip():
                g6_problems.append("empty_message")
            if getattr(resp, "intent", None) != "travel_planning":
                g6_problems.append("unexpected_intent")
            if stage == "confirmed" and data and isinstance(data.get("routes"), list) and data.get("routes"):
                pinfo = getattr(resp, "personalization_info", None) or {}
                if not isinstance(pinfo.get("behavior_scaffold"), dict):
                    g6_problems.append("missing_behavior_scaffold")
        gates.append(HarnessGateResult("G6_delivery_completeness", not g6_problems, tuple(g6_problems)))
        all_violations.extend(g6_problems)

        return HarnessVerification(
            passed=(len(all_violations) == 0),
            gates=gates,
            violations=list(dict.fromkeys(all_violations)),
        )


class TravelHarnessRepair:
    """Bounded deterministic self-healer operating strictly on verified observations."""

    def repair(self, ctx: TravelHarnessContext, verification: HarnessVerification) -> List[str]:
        repairs: List[str] = []
        violations = set(verification.violations)
        data = ctx.tool_result if isinstance(ctx.tool_result, dict) else None
        excluded = ctx.excluded_modes()

        # Repair G3: Strip fabricated 0 kg carbon on non-zero-emission motorized modes
        if any(v.startswith("fabricated_zero_carbon:") for v in violations) and data is not None:
            for route in _iter_all_routes(data):
                rtype = str(route.get("type") or route.get("mode") or "?")
                ckg = route.get("carbon_kg")
                dist = route.get("distance_km")
                if (
                    isinstance(ckg, (int, float))
                    and not isinstance(ckg, bool)
                    and ckg == 0
                    and rtype not in _ZERO_EMISSION_MODES
                    and isinstance(dist, (int, float))
                    and dist > 0
                ):
                    route["carbon_kg"] = None
                    route["carbon_status"] = "unknown"
                    route["carbon_note"] = "缺少适用碳排因子，已按未知处理（未按0估算）"
                    repairs.append(f"stripped_fabricated_zero_carbon:{rtype}")
            if isinstance(ctx.carbon_audit, dict):
                ctx.carbon_audit["issues"] = []
                ctx.carbon_audit["boundary_honest"] = True

        # Repair G1/G2/G5: Re-select highest-scored eligible verified route (or clear if none eligible)
        needs_route_reselect = any(
            v.startswith(pfx)
            for v in violations
            for pfx in (
                "recommendation_ineligible",
                "recommendation_not_observed",
                "recommendation_missing",
                "recommendation_not_highest_scored",
                "weather_unsafe_recommendation:",
                "excluded_mode_recommended:",
                "short_walk_cycling_recommended",
            )
        )
        if needs_route_reselect and data is not None and isinstance(data.get("routes"), list):
            routes = data["routes"]
            eligible_idxs = _eligible_route_indexes(data, excluded)
            if eligible_idxs:
                best_idx = max(
                    eligible_idxs,
                    key=lambda i: float(routes[i].get("score"))
                    if isinstance(routes[i].get("score"), (int, float))
                    and not isinstance(routes[i].get("score"), bool)
                    else -1.0,
                )
                chosen = routes[best_idx]
                data["recommended"] = chosen
                repairs.append(f"reselected_eligible_recommendation:{chosen.get('type')}")
                if ctx.response is not None and isinstance(getattr(ctx.response, "message", None), str):
                    note = f"\n\n🛡️ [稳定护栏已自动校准] 已按天气与个人约束切换推荐为：**{chosen.get('type')}**。"
                    if note.strip() not in ctx.response.message:
                        ctx.response.message += note
            else:
                data["recommended"] = None
                repairs.append("cleared_ineligible_recommendation_none_eligible")
                if ctx.response is not None and isinstance(getattr(ctx.response, "message", None), str):
                    note = "\n\n🛡️ [稳定护栏] 当前天气或个人限制下暂无合格推荐方式，已保留全部已查路线供自主选择。"
                    if note.strip() not in ctx.response.message:
                        ctx.response.message += note

        # Repair G6: Delivery completeness (intent, empty message, missing scaffold)
        resp = ctx.response
        if resp is not None:
            if "unexpected_intent" in violations:
                resp.intent = "travel_planning"
                repairs.append("normalized_intent")
            if "empty_message" in violations:
                resp.message = "已完成本次出行路线核查，请查看下方结构化方案与约束说明。"
                repairs.append("populated_fallback_message")
            if "missing_behavior_scaffold" in violations:
                pinfo = getattr(resp, "personalization_info", None)
                if not isinstance(pinfo, dict):
                    pinfo = {}
                    resp.personalization_info = pinfo
                rec_type = (
                    str((data.get("recommended") or {}).get("type") or "推荐低碳方案")
                    if isinstance(data, dict) and isinstance(data.get("recommended"), dict)
                    else "低碳公共交通方案"
                )
                primary_id = "cycling" if "骑行" in rec_type else ("walking" if "步行" in rec_type else "transit")
                scaffold = select_behavior_scaffold(
                    stage=ctx.stage or "准备",
                    primary_action_id=primary_id,
                    primary_action_title=f"优先尝试{rec_type}",
                    behavior_key="commute_transit",
                    user_id=ctx.user_id,
                )
                scaffold = dict(scaffold)
                scaffold["if_then_plan"] = {
                    "cue": "出发前 10 分钟核对天气与实时班次",
                    "action": f"优先按已核验的「{rec_type}」出发",
                    "fallback": "如遇天气变化或赶时间，平滑切换至备选公共交通方案",
                }
                pinfo["behavior_scaffold"] = scaffold
                ctx.behavior_scaffold = scaffold
                repairs.append("attached_fallback_behavior_scaffold")

        return repairs


class TravelHarness:
    """Outer deterministic shell orchestrating composable TravelSkills with verification & repair."""

    def __init__(
        self,
        *,
        registry: Optional[TravelSkillRegistry] = None,
        planner: Optional[TravelSkillPlanner] = None,
        verifier: Optional[TravelHarnessVerifier] = None,
        repairer: Optional[TravelHarnessRepair] = None,
        max_repair_passes: int = 2,
    ) -> None:
        self.registry = registry or default_travel_skill_registry()
        self.planner = planner or TravelSkillPlanner(self.registry)
        self.verifier = verifier or TravelHarnessVerifier()
        self.repairer = repairer or TravelHarnessRepair()
        self.max_repair_passes = max(0, int(max_repair_passes))

    @staticmethod
    def is_enabled() -> bool:
        return os.environ.get("GREEN_AGENT_TRAVEL_HARNESS", "1").strip().lower() not in (
            "0",
            "false",
            "off",
            "no",
        )

    def _checkpoint(self, ctx: TravelHarnessContext) -> None:
        checkpoint_current_run(ctx.user_id, ctx.conversation_id)
        if ctx.cancel_event is not None and ctx.cancel_event.is_set():
            raise JobCancelled()

    def _run_skill_isolated(self, skill: TravelSkill, ctx: TravelHarnessContext) -> SkillOutcome:
        self._checkpoint(ctx)
        if not skill.can_run(ctx):
            outcome = SkillOutcome(skill_name=skill.name, status="skipped", summary="当前轮次无需执行该技能")
            ctx.skill_outcomes.append(outcome)
            return outcome

        t0 = time.perf_counter()
        trace_idx = None
        if ctx.trace is not None and hasattr(ctx.trace, "start"):
            # Emit observable skill step for live Codex timeline without interfering with domain phases
            try:
                trace_idx = ctx.trace.start(
                    "skill",
                    f"技能编排 · {skill.name}",
                    {"summary": skill.summary, "public_args": {"skill": skill.name, "role": skill.role}},
                )
            except Exception:
                trace_idx = None

        try:
            outcome = skill.run(ctx)
            outcome.latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ctx.skill_outcomes.append(outcome)
            if outcome.status == "degraded" and skill.name not in ctx.degraded_skills:
                ctx.degraded_skills.append(skill.name)
            if trace_idx is not None:
                ctx.trace.finish(
                    trace_idx,
                    {"summary": outcome.summary, "public_args": {"skill": skill.name, "status": outcome.status}},
                    status="done" if outcome.status in ("ok", "degraded") else outcome.status,
                )
            return outcome
        except _PASSTHROUGH_ERRORS:
            if trace_idx is not None:
                try:
                    ctx.trace.finish(trace_idx, {"summary": "运行已取消或触达预算边界"}, status="error")
                except Exception:
                    pass
            raise
        except Exception as exc:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            err_text = f"{type(exc).__name__}: {exc}"
            if skill.role == "critical":
                if trace_idx is not None:
                    try:
                        ctx.trace.finish(trace_idx, {"summary": f"关键技能失败：{type(exc).__name__}"}, status="error")
                    except Exception:
                        pass
                raise
            # Enrichment skill error -> isolate & gracefully degrade without breaking core travel delivery!
            _log.warning("[travel-harness] enrichment skill %s degraded: %s", skill.name, err_text)
            ctx.degraded_skills.append(skill.name)
            outcome = SkillOutcome(
                skill_name=skill.name,
                status="degraded",
                summary=f"非关键增强技能异常已隔离降级（{type(exc).__name__}）",
                error=err_text,
                latency_ms=elapsed,
            )
            ctx.skill_outcomes.append(outcome)
            if trace_idx is not None:
                try:
                    ctx.trace.finish(
                        trace_idx,
                        {"summary": outcome.summary, "public_args": {"skill": skill.name, "degraded": True}},
                        status="partial",
                    )
                except Exception:
                    pass
            return outcome

    def execute(
        self,
        ctx: TravelHarnessContext,
        *,
        model_hints: Optional[Sequence[str]] = None,
    ) -> Any:
        t_start = time.perf_counter()
        self._checkpoint(ctx)

        # 1. Mandatory Intake Skill first
        intake = self.registry.get("travel_intent_intake")
        planned: List[str] = []
        if intake is not None:
            planned.append(intake.name)
            self._run_skill_isolated(intake, ctx)

        # 2. Plan minimal skill DAG
        tail_plan = self.planner.plan(ctx, model_hints=model_hints)
        planned.extend(tail_plan)

        # 3. Execute DAG inside isolated per-skill sandbox
        for skill_name in tail_plan:
            skill = self.registry.get(skill_name)
            if skill is None:
                continue
            self._run_skill_isolated(skill, ctx)

        # 4. Deterministic 6-Gate Verify -> Bounded Self-Healing Repair loop
        verification = self.verifier.verify(ctx)
        repairs_applied: List[str] = []
        repair_passes = 0
        while not verification.passed and repair_passes < self.max_repair_passes:
            self._checkpoint(ctx)
            pass_repairs = self.repairer.repair(ctx, verification)
            if not pass_repairs:
                break
            repair_passes += 1
            repairs_applied.extend(pass_repairs)
            verification = self.verifier.verify(ctx)

        # 5. Attach structured, privacy-safe HarnessReport onto response
        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        report = HarnessReport(
            request_kind=ctx.request_kind,
            planned_skills=planned,
            executed_skills=[o.skill_name for o in ctx.skill_outcomes if o.status != "skipped"],
            degraded_skills=list(dict.fromkeys(ctx.degraded_skills)),
            skill_timings_ms={o.skill_name: o.latency_ms for o in ctx.skill_outcomes if o.status != "skipped"},
            gates_passed=verification.passed,
            gates={g.gate: g.passed for g in verification.gates},
            violations=list(verification.violations),
            repairs_applied=repairs_applied,
            repair_passes=repair_passes,
            total_ms=total_ms,
        )

        if ctx.response is not None:
            pinfo = getattr(ctx.response, "personalization_info", None)
            if not isinstance(pinfo, dict):
                pinfo = {}
                ctx.response.personalization_info = pinfo
            stage = resolve_travel_stage(ctx)
            pinfo["travel_stage"] = stage
            if isinstance(ctx.tool_result, dict):
                ctx.tool_result["travel_stage"] = stage
            report_dict = report.to_dict()
            pinfo["travel_harness"] = report_dict
            data = ctx.tool_result
            if isinstance(data, dict):
                data.pop("preview_indexes", None)
                if (stage == "choosing" and report.gates_passed and data.get("route_scope") == "local"
                        and data.get("request_kind") == "route" and not data.get("itinerary") and data.get("recommended")):
                    data["preview_indexes"] = _eligible_route_indexes(data, ctx.excluded_modes())
            # Step 6: Render verified interactive Travel HTML report ONLY AFTER confirmed + 6-gate verification passes!
            if stage == "confirmed" and report.gates_passed:
                render_verified_travel_html_report(ctx, report_dict)
        return ctx.response


def run_travel_with_harness(
    agent: Any,
    user_id: str,
    message: str,
    conversation_id: str,
    *,
    user_city: Optional[str] = None,
    user_location: Optional[Dict[str, Any]] = None,
    cancel_event: Any = None,
    trace: Any = None,
    wiki_context: Any = None,
    tool_factory: Any = None,
    response_factory: Any = None,
    logger: Any = None,
) -> Any:
    """Thin entry point invoked by GreenAgent._handle_travel_planning (keeps core.py <30 lines)."""
    from agent.domain_execution import DomainInvocation, run_domain
    from agent.travel.itinerary import request_for_task
    from agent.travel.request import parse_travel_request
    from agent.travel.route_handler import RouteHandler, RouteOptions, RouteServices

    store = getattr(agent, "_dialogue_store", None)
    state = store.load(user_id, conversation_id) if store else {}
    request = (
        request_for_task(state, message, user_id=user_id, conversation_id=conversation_id)
        or parse_travel_request(message)
    )
    context = current_run()
    cancel_event = cancel_event if cancel_event is not None else (context.cancel_event if context is not None else None)
    services = RouteServices(
        tool_factory=tool_factory,
        response_factory=response_factory,
        increment_count=agent._increment_conversation_count,
        save_turn=agent._save_conversation,
        logger=logger or _log,
    )
    commute_mode = None
    stage = "准备"
    try:
        profile = agent.profile_manager.get_profile(user_id, refresh=True) or {}
        commute_mode = ((profile.get("behavior_profile") or {}).get("travel_habits") or {}).get("commute_mode")
        if commute_mode not in ("walk", "bike", "bus", "subway", "drive"):
            commute_mode = None
        raw_stage = (profile.get("eco_profile") or {}).get("behavior_stage")
        if isinstance(raw_stage, str) and raw_stage.strip():
            stage = raw_stage.strip()
    except Exception:
        commute_mode = None

    def _run_route(ctx: TravelHarnessContext) -> Any:
        handler = RouteHandler(services, ctx.request, RouteOptions(user_city, user_location, commute_mode))
        response = run_domain(handler, DomainInvocation(user_id, conversation_id, message, trace, cancel_event, wiki_context))
        if handler.current_projection is not None:
            ctx.belief_projection = handler.current_projection
        return response

    def _run_itinerary(ctx: TravelHarnessContext) -> Any:
        return agent._handle_itinerary_advice(
            user_id,
            message,
            conversation_id,
            ctx.request,
            cancel_event=cancel_event,
            trace=trace,
            wiki_context=wiki_context,
            user_location=user_location,
        )

    if not TravelHarness.is_enabled():
        if request.kind == "itinerary":
            return _run_itinerary(
                TravelHarnessContext(user_id=user_id, conversation_id=conversation_id, message=message, request=request)
            )
        return _run_route(
            TravelHarnessContext(user_id=user_id, conversation_id=conversation_id, message=message, request=request)
        )

    try:
        from user_profile.belief_ledger import ScopedBeliefStore
        belief_store = ScopedBeliefStore()
    except Exception:
        belief_store = None
    try:
        from agent.decision.exposure_ledger import ExposureChoiceLedger
        exposure_ledger = ExposureChoiceLedger()
    except Exception:
        exposure_ledger = None

    harness_ctx = TravelHarnessContext(
        user_id=user_id,
        conversation_id=conversation_id,
        message=message,
        trace=trace,
        cancel_event=cancel_event,
        wiki_context=wiki_context,
        user_city=user_city,
        user_location=user_location,
        commute_mode=commute_mode,
        dialogue_state=state if isinstance(state, dict) else {},
        request=request,
        stage=stage,
        route_runner=_run_route,
        itinerary_runner=_run_itinerary,
        belief_store=belief_store,
        exposure_ledger=exposure_ledger,
    )
    return TravelHarness().execute(harness_ctx)


def confirm_travel_route_with_harness(
    agent: Any,
    user_id: str,
    conversation_id: str,
    pending_snapshot: Dict[str, Any],
    *,
    requested_mode: Optional[str] = None,
    requested_id: Optional[str] = None,
    trace: Any = None,
    response_factory: Any = None,
) -> Any:
    """Confirm a previously verified intra-city route without extra external map calls.

    Transitions travel_stage 'choosing' -> 'confirmed', records the user's real choice in
    ExposureChoiceLedger, runs TravelBehaviorClosureSkill + 6-Gate Verifier + TravelHTMLReporter.
    """
    from copy import deepcopy
    from agent.travel.route_handler import render_confirmed_route_message
    from utils.helpers import get_current_datetime

    data = deepcopy(pending_snapshot.get("tool_result") or {})
    routes = data.get("routes") if isinstance(data.get("routes"), list) else []
    if not routes:
        return None
    want = str(requested_mode or "").strip()
    options = [(i, r) for i, r in enumerate(routes) if isinstance(r, dict)]
    if requested_id is not None:
        matches = [(i, r) for i, r in options if requested_id and r.get("choice_id") == requested_id
                   and (not want or r.get("type") == want)]
    elif want:
        matches = [(i, r) for i, r in options if r.get("type") == want]
        if not matches:
            matches = [(i, r) for i, r in options if want in str(r.get("type") or "")]
    else:
        rec = data.get("recommended") or {}
        matches = [(i, r) for i, r in options if r == rec or
                   (rec.get("choice_id") and r.get("choice_id") == rec["choice_id"])]
    if len(matches) != 1:
        return None
    index, chosen = matches[0]
    if chosen.get("recommendation_eligible") is False:
        return None
    if chosen.get("choice_id"):
        data["confirmed_choice_id"] = chosen["choice_id"]
    chosen_type = str(chosen.get("type") or chosen.get("mode") or "推荐方案")
    data["recommended"] = chosen
    data["confirmed_route"] = chosen_type
    data["travel_stage"] = "confirmed"
    data["travel_substage"] = "route_confirmed"
    msg = render_confirmed_route_message(data, chosen)

    exp_id = pending_snapshot.get("exposure_decision_id")
    stage = "准备"
    try:
        profile = agent.profile_manager.get_profile(user_id, refresh=True) or {}
        raw_stage = (profile.get("eco_profile") or {}).get("behavior_stage")
        if isinstance(raw_stage, str) and raw_stage.strip():
            stage = raw_stage.strip()
    except Exception:
        pass

    base_resp = response_factory(
        message=msg,
        conversation_id=conversation_id,
        intent="travel_planning",
        suggestions=["记录本次低碳出行打卡", "调整出行偏好权重", "换一条备选路线"],
        tool_result=data,
        personalization_info={
            "travel_stage": "confirmed",
            "confirmed_route": chosen_type,
            **({"exposure_decision_id": exp_id} if exp_id else {}),
        },
        timestamp=get_current_datetime(),
    )

    try:
        from user_profile.belief_ledger import ScopedBeliefStore
        belief_store = ScopedBeliefStore()
    except Exception:
        belief_store = None

    harness_ctx = TravelHarnessContext(
        user_id=user_id,
        conversation_id=conversation_id,
        message=f"确认按{chosen_type}方案出发",
        trace=trace,
        request_kind="route",
        stage=stage,
        route_runner=lambda _c: base_resp,
        belief_store=belief_store,
    )
    harness_ctx.exposure_decision_id = exp_id
    harness_ctx.dialogue_state['confirmed_index'] = index
    harness = TravelHarness()
    # A repair may replace a recommendation, never a user's explicit selection.
    harness.max_repair_passes = 0
    result = harness.execute(harness_ctx)
    if not (result.personalization_info.get('travel_harness') or {}).get('gates_passed'):
        return None
    if exp_id:
        try:
            from agent.decision.exposure_ledger import ExposureChoiceLedger
            ExposureChoiceLedger().record_choice(
                user_id=user_id,
                decision_id=str(exp_id),
                choice_status="chosen",
                selected_ids=[chosen_type] if chosen_type else [],
            )
        except Exception:
            pass

    return result

