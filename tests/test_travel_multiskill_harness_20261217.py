"""Comprehensive unit, integration, and chaos-stability tests for Multi-Skill TravelHarness."""
from __future__ import annotations

from copy import deepcopy
from datetime import date
from threading import Event
from types import SimpleNamespace
import pytest

from agent.trace import JobCancelled, Trace
from agent.travel.harness import (
    TravelHarness,
    TravelSkillPlanner,
)
from agent.travel.skills import (
    SkillOutcome,
    TravelHarnessContext,
    TravelSkill,
    TravelSkillRegistry,
    default_travel_skill_registry,
)
from user_profile.belief_ledger import BeliefEvent, ScopedBeliefStore


def _make_response(routes, recommended=None, weather=None, message="初始方案", pinfo=None):
    data = {
        "origin": "北京西单",
        "destination": "北京国贸",
        "routes": routes,
        "recommended": recommended,
        "weather": weather or {"description": "晴", "temp_c": 22, "weathercode": 0, "cycling_ok": True},
        "weights": {"carbon": 0.4, "cost": 0.2, "duration": 0.2, "weather": 0.2},
    }
    return SimpleNamespace(
        message=message,
        intent="travel_planning",
        tool_result=data,
        personalization_info=dict(pinfo or {}),
    )


def _sample_routes():
    return [
        {
            "type": "地铁",
            "distance_km": 8.2,
            "duration_min": 24,
            "cost_yuan": 4.0,
            "carbon_kg": 0.28,
            "score": 0.82,
            "recommendation_eligible": True,
        },
        {
            "type": "骑行",
            "distance_km": 7.5,
            "duration_min": 29,
            "cost_yuan": 1.5,
            "carbon_kg": 0.0,
            "score": 0.91,
            "recommendation_eligible": True,
        },
        {
            "type": "自驾",
            "distance_km": 9.4,
            "duration_min": 22,
            "cost_yuan": 18.0,
            "carbon_kg": 1.65,
            "score": 0.41,
            "recommendation_eligible": True,
        },
    ]


def test_registry_has_seven_skills_and_planner_locks_mandatory_gates():
    reg = default_travel_skill_registry()
    assert len(reg.names()) == 7
    planner = TravelSkillPlanner(reg)

    ctx_route = TravelHarnessContext(user_id="u1", conversation_id="c1", message="从西单到国贸", request_kind="route")
    plan = planner.plan(ctx_route, model_hints=["travel_route_acquisition"])
    assert plan[0] == "travel_route_acquisition"
    assert "travel_carbon_audit" in plan
    assert plan[-1] == "travel_delivery_presenter"

    ctx_it = TravelHarnessContext(user_id="u1", conversation_id="c1", message="杭州3日游", request_kind="itinerary")
    plan_it = planner.plan(ctx_it)
    assert plan_it[0] == "travel_itinerary_orchestrator"
    assert "travel_carbon_audit" in plan_it
    assert plan_it[-1] == "travel_delivery_presenter"


def test_happy_path_route_runs_full_multiskill_dag_and_passes_six_gates():
    routes = _sample_routes()
    resp = _make_response(routes, recommended=routes[1])
    ctx = TravelHarnessContext(
        user_id="u1",
        conversation_id="c1",
        message="从北京西单到北京国贸怎么走",
        trace=Trace(),
        route_runner=lambda _c: resp,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert h["mode"] == "multi_skill_harness"
    assert h["gates_passed"] is True
    assert all(h["gates"].values())
    assert h["repairs_applied"] == []
    assert h["degraded_skills"] == []
    assert "travel_carbon_audit" in h["executed_skills"]
    assert "travel_behavior_closure" in h["executed_skills"]
    assert out.personalization_info["behavior_scaffold"]["if_then_plan"]["action"]


def test_chaos_rainy_cycling_recommendation_self_heals_deterministically():
    routes = _sample_routes()
    # Provider erroneously recommends cycling despite heavy rain!
    resp = _make_response(
        routes,
        recommended=routes[1],
        weather={"description": "大雨", "temp_c": 16, "weathercode": 65, "cycling_ok": False},
    )
    ctx = TravelHarnessContext(
        user_id="u_rain",
        conversation_id="c_rain",
        message="从北京西单到北京国贸",
        route_runner=lambda _c: resp,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert h["gates_passed"] is True
    assert out.tool_result["recommended"]["type"] == "地铁"
    assert any("reselected_eligible_recommendation:地铁" in r for r in h["repairs_applied"])
    assert "地铁" in out.message


def test_chaos_scoped_belief_exclusion_blocks_cycling_and_repairs(tmp_path):
    from user_profile.belief_extractor import apply_extracted_beliefs, extract_beliefs

    store = ScopedBeliefStore(db_path=tmp_path / "beliefs.db")
    ext = extract_beliefs("以后都不要推荐骑行", domain_hint="travel", eval_date=date.today())
    apply_extracted_beliefs(store, "u_scope", ext, turn_id="t0", eval_date=date.today())
    routes = _sample_routes()
    resp = _make_response(routes, recommended=routes[1])  # cycling
    ctx = TravelHarnessContext(
        user_id="u_scope",
        conversation_id="c_scope",
        message="从北京西单到北京国贸",
        route_runner=lambda _c: resp,
        belief_store=store,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert h["gates_passed"] is True
    assert out.tool_result["recommended"]["type"] == "地铁"


def test_chaos_short_walk_guard_replaces_cycling_with_walking():
    routes = [
        {"type": "步行", "distance_km": 0.4, "duration_min": 5, "cost_yuan": 0.0, "carbon_kg": 0.0, "score": 0.85, "recommendation_eligible": True},
        {"type": "骑行", "distance_km": 0.45, "duration_min": 3, "cost_yuan": 1.5, "carbon_kg": 0.0, "score": 0.92, "recommendation_eligible": True},
    ]
    resp = _make_response(routes, recommended=routes[1])  # erroneously picked cycling under 0.5km
    ctx = TravelHarnessContext(
        user_id="u_walk",
        conversation_id="c_walk",
        message="从A到B",
        route_runner=lambda _c: resp,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert h["gates_passed"] is True
    assert out.tool_result["recommended"]["type"] == "步行"


def test_chaos_fabricated_zero_carbon_on_driving_stripped_by_g3_repair():
    routes = _sample_routes()
    routes[2]["carbon_kg"] = 0.0  # illegally fabricated 0 kg for 9.4km driving!
    resp = _make_response(routes, recommended=routes[1])
    ctx = TravelHarnessContext(
        user_id="u_carb",
        conversation_id="c_carb",
        message="从西单到国贸",
        route_runner=lambda _c: resp,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert h["gates_passed"] is True
    assert out.tool_result["routes"][2]["carbon_kg"] is None
    assert out.tool_result["routes"][2]["carbon_status"] == "unknown"
    assert "stripped_fabricated_zero_carbon:自驾" in h["repairs_applied"]


def test_chaos_lower_scored_recommendation_corrected_by_g5_repair():
    routes = _sample_routes()
    resp = _make_response(routes, recommended=routes[2])  # driving (0.41) instead of cycling (0.91)
    ctx = TravelHarnessContext(
        user_id="u_rank",
        conversation_id="c_rank",
        message="从西单到国贸",
        route_runner=lambda _c: resp,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert h["gates_passed"] is True
    assert out.tool_result["recommended"]["type"] == "骑行"
    assert any("reselected_eligible_recommendation:骑行" in r for r in h["repairs_applied"])


def test_chaos_enrichment_skill_crash_isolated_and_self_healed():
    class CrashingClosureSkill(TravelSkill):
        name = "travel_behavior_closure"
        role = "enrichment"
        summary = "boom"

        def run(self, ctx: TravelHarnessContext) -> SkillOutcome:
            raise RuntimeError("simulated enrichment failure")

    reg = default_travel_skill_registry()
    reg.register(CrashingClosureSkill())
    routes = _sample_routes()
    resp = _make_response(routes, recommended=routes[1])
    ctx = TravelHarnessContext(
        user_id="u_deg",
        conversation_id="c_deg",
        message="从西单到国贸",
        route_runner=lambda _c: resp,
    )
    out = TravelHarness(registry=reg).execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert "travel_behavior_closure" in h["degraded_skills"]
    assert "attached_fallback_behavior_scaffold" in h["repairs_applied"]
    assert h["gates_passed"] is True
    assert out.personalization_info["behavior_scaffold"]["if_then_plan"]["action"]


def test_chaos_zero_eligible_routes_clears_invalid_recommendation():
    routes = _sample_routes()
    for r in routes:
        r["recommendation_eligible"] = False
    resp = _make_response(routes, recommended=routes[0])
    ctx = TravelHarnessContext(
        user_id="u_none",
        conversation_id="c_none",
        message="从西单到国贸",
        route_runner=lambda _c: resp,
    )
    out = TravelHarness().execute(ctx)
    h = out.personalization_info["travel_harness"]
    assert out.tool_result["recommended"] is None
    assert "cleared_ineligible_recommendation_none_eligible" in h["repairs_applied"]


def test_cancel_event_stops_harness_immediately_without_running_skills():
    ev = Event()
    ev.set()
    called = []
    ctx = TravelHarnessContext(
        user_id="u_cancel",
        conversation_id="c_cancel",
        message="从西单到国贸",
        cancel_event=ev,
        route_runner=lambda _c: called.append(1),
    )
    with pytest.raises(JobCancelled):
        TravelHarness().execute(ctx)
    assert called == []


def test_local_replan_routes_to_local_dependency_recompute_without_full_itinerary():
    called = {"local": 0, "full": 0}
    resp = SimpleNamespace(
        message="已按局部依赖仅重算第2天路段，酒店与第1/3天保持不变。",
        intent="travel_planning",
        tool_result={"itinerary": {"days": [{"day": 1, "places": [], "legs": []}, {"day": 2, "places": [], "legs": []}]}},
        personalization_info={},
    )

    def local_fn(ctx):
        called["local"] += 1
        return {"response": resp, "summary": {"recomputed_days": [2], "preserved_hotel": True}}

    ctx = TravelHarnessContext(
        user_id="u_loc",
        conversation_id="c_loc",
        message="第二天下雨不骑车，酒店别变",
        dialogue_state={"itinerary": {"days": [{"day": 1}, {"day": 2}]}},
        local_replan_fn=local_fn,
        itinerary_runner=lambda _c: called.__setitem__("full", called["full"] + 1),
    )
    out = TravelHarness().execute(ctx)
    assert called == {"local": 1, "full": 0}
    assert out.personalization_info["local_replan"]["preserved_hotel"] is True
    assert out.personalization_info["travel_harness"]["request_kind"] == "local_replan"


def test_harness_kill_switch_env(monkeypatch):
    monkeypatch.setenv("GREEN_AGENT_TRAVEL_HARNESS", "0")
    assert TravelHarness.is_enabled() is False
    monkeypatch.setenv("GREEN_AGENT_TRAVEL_HARNESS", "1")
    assert TravelHarness.is_enabled() is True
