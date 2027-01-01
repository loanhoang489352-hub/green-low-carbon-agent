"""Isolated verification suite for the 4-pillar thesis & Antigravity upgrade (2026-12-17)."""
from __future__ import annotations

from datetime import date, timedelta
import json
import time
from types import SimpleNamespace

import pytest

from agent.behavior_closure import (
    STAGES_ORDERED,
    build_implementation_intention,
    compute_adaptive_difficulty,
    diagnose_barriers_and_adapt,
    select_behavior_scaffold,
)
from agent.decision.exposure_ledger import ExposureChoiceLedger
from agent.decision.scorer import score_energy_actions, score_travel_routes
from agent.energy.models import HouseholdProfile
from agent.energy.planner import EnergyPlanner
from agent.energy.tracker import ActionTracker
from agent.energy.weekly import WeeklyEnergy
from agent.reflector import reflect_and_revise
from agent.runtime_v2 import AgentRuntimeV2, local_dependency_recompute
from agent.skill_router import ProgressiveSkillRouter
from agent.subagent_runner import BoundedSubagentRunner, SubagentTask
from user_profile.belief_extractor import (
    apply_extracted_beliefs,
    extract_beliefs,
    extract_beliefs_deterministic,
)
from user_profile.belief_ledger import ScopedBeliefStore
from user_profile.conversation_facts import extract_priority_preference
from user_profile.personalized_recommender import PersonalizedRecommendationEngine


# ======================== Pillar 1: Scoped Belief Engine ========================


def test_unseen_probe_12_of_12_colloquial_priorities():
    """All 12 post-freeze exploratory probe cases (previously 6/12) now pass cleanly."""
    import importlib.util
    from pathlib import Path
    probe_path = Path(__file__).resolve().parents[1] / "docs" / "research" / "green-lean-20261216" / "probe.py"
    spec = importlib.util.spec_from_file_location("lean_probe_20261216", probe_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for expected, sentences in mod.CASES.items():
        for sent in sentences:
            assert extract_priority_preference(sent, energy_context=True) == expected, sent
            ext = extract_beliefs_deterministic(sent, domain_hint="energy")
            prefs = [b for b in ext.beliefs if b.category == "soft_preference"]
            assert prefs and prefs[0].value["priority"] == expected, sent


def test_compound_multi_clause_extraction_and_four_ledger_separation(tmp_path):
    """Single colloquial utterance splits into standing preference + date-bounded barrier + baseline habit."""
    store = ScopedBeliefStore(tmp_path / "belief.db")
    day1 = date(2026, 12, 17)
    msg = "平时想省钱，但这周家里来客人怕热别调高空调，而且洗衣机我早就攒满再洗了"
    ext = extract_beliefs(msg, domain_hint="energy", eval_date=day1)
    assert len(ext.beliefs) >= 3
    apply_extracted_beliefs(store, "u1", ext, turn_id="t1", eval_date=day1)

    # During week 1 (day1 + 2): ac_temp_up_1c excluded by temporary barrier, washer_full_load in B0, priority money
    p_week1 = store.project("u1", domain="energy", eval_date=day1 + timedelta(days=2), turn_id="t2")
    assert p_week1.effective_priority == "money"
    assert "ac_temp_up_1c" in p_week1.excluded_targets
    assert "washer_full_load" in p_week1.already_doing_targets
    assert p_week1.memory_reuse_ratio > 0

    # After 10 days (week 1 expired): ac_temp_up_1c AUTOMATICALLY recovers eligibility!
    p_week2 = store.project("u1", domain="energy", eval_date=day1 + timedelta(days=10), turn_id="t3")
    assert p_week2.effective_priority == "money"
    assert "ac_temp_up_1c" not in p_week2.excluded_targets
    assert any(item["target"] == "ac_temp_up_1c" for item in p_week2.expired_or_lifted_constraints)
    assert "washer_full_load" in p_week2.already_doing_targets


def test_rainy_cycling_vs_standing_rejection_and_retraction(tmp_path):
    """Rainy-day rejection recovers on sunny day; standing rejection persists until retracted."""
    store = ScopedBeliefStore(tmp_path / "belief.db")
    d1 = date(2026, 12, 17)

    # User A: "今天下雨，不骑车"
    ext_rain = extract_beliefs("今天下雨，不骑车", domain_hint="travel", eval_date=d1)
    apply_extracted_beliefs(store, "user_rain", ext_rain, turn_id="t1", eval_date=d1)
    proj_rain = store.project("user_rain", domain="travel", eval_date=d1, eval_context={"weather_bad": True}, turn_id="t1")
    proj_sun = store.project("user_rain", domain="travel", eval_date=d1 + timedelta(days=1), eval_context={"weather_bad": False}, turn_id="t2")
    assert "cycling" in proj_rain.excluded_targets
    assert "cycling" not in proj_sun.excluded_targets  # recovered on sunny day!

    # User B: "以后都不要给我推荐骑车"
    ext_stand = extract_beliefs("以后都不要给我推荐骑车", domain_hint="travel", eval_date=d1)
    apply_extracted_beliefs(store, "user_stand", ext_stand, turn_id="t1", eval_date=d1)
    proj_later = store.project("user_stand", domain="travel", eval_date=d1 + timedelta(days=30), eval_context={"weather_bad": False}, turn_id="t2")
    assert "cycling" in proj_later.excluded_targets  # still respected 30 days later!

    # Compare with Arm C (recency_ttl=7d) which WRONGLY forgets standing rejection after 30 days!
    proj_ttl = store.project("user_stand", domain="travel", eval_date=d1 + timedelta(days=30), strategy="recency_ttl", uniform_ttl_days=7)
    assert "cycling" not in proj_ttl.excluded_targets

    # User B retracts: "撤销之前不推荐骑车"
    ext_ret = extract_beliefs("撤销之前不推荐骑车", domain_hint="travel", eval_date=d1 + timedelta(days=31))
    apply_extracted_beliefs(store, "user_stand", ext_ret, turn_id="t3", eval_date=d1 + timedelta(days=31))
    proj_after_ret = store.project("user_stand", domain="travel", eval_date=d1 + timedelta(days=31), turn_id="t3")
    assert "cycling" not in proj_after_ret.excluded_targets


def test_ambiguous_short_refusal_never_becomes_permanent_tag(tmp_path):
    store = ScopedBeliefStore(tmp_path / "belief.db")
    d1 = date(2026, 12, 17)
    ext = extract_beliefs("算了", domain_hint="energy", eval_date=d1, pending_target="water_bathing_shorter")
    assert ext.clarification_prompt is not None
    apply_extracted_beliefs(store, "u_amb", ext, turn_id="t1", eval_date=d1)

    p_same = store.project("u_amb", domain="energy", eval_date=d1, turn_id="t1")
    p_next = store.project("u_amb", domain="energy", eval_date=d1 + timedelta(days=1), turn_id="t2")
    assert "water_bathing_shorter" in p_same.excluded_targets
    assert "water_bathing_shorter" not in p_next.excluded_targets


def test_llm_hybrid_extractor_rejects_hallucinated_span():
    class FakeLLM:
        def chat(self, messages, **kwargs):
            return SimpleNamespace(content=json.dumps([
                {
                    "domain": "energy", "category": "scoped_constraint", "target": "ac_temp_up_1c",
                    "value": {"excluded": True}, "attribution": "standing_dislike",
                    "scope_type": "standing", "valid_until": None, "condition": {},
                    "evidence_span": "这段话用户根本没说过",
                },
                {
                    "domain": "travel", "category": "scoped_constraint", "target": "walking",
                    "value": {"excluded": True}, "attribution": "temporary_barrier",
                    "scope_type": "date_bounded", "valid_until": "2026-12-24", "condition": {},
                    "evidence_span": "最近脚扭了不想多走路",
                },
            ], ensure_ascii=False))

    ext = extract_beliefs("最近脚扭了不想多走路", domain_hint="travel", eval_date=date(2026, 12, 17), llm_client=FakeLLM())
    assert ext.used_llm is True
    assert len(ext.beliefs) == 1
    assert ext.beliefs[0].target == "walking"
    assert ext.beliefs[0].source == "llm_extracted_verified"


# ======================== Pillar 2: Multi-Attribute Scorer & Exposure Ledger ========================


def _sample_profile(priority: str = "money") -> HouseholdProfile:
    return HouseholdProfile.from_dict({
        "user_id": "u_test",
        "city": "beijing",
        "family_size": 3,
        "home_size_sqm": 90.0,
        "monthly_electricity_bill": 180.0,
        "monthly_water_bill": 50.0,
        "monthly_gas_bill": 0.0,
        "uses_gas": False,
        "appliances": ["空调", "电热水器", "洗衣机", "冰箱", "灯具"],
        "shower_minutes": 8.0,
        "shower_flow_lpm": 9.0,
        "showers_per_person_week": 5.0,
        "water_price_per_m3": 4.0,
        "priority": priority,
    })


def test_energy_utility_v2_differentiates_all_four_priorities_and_quantifies_eco():
    """Fixes Review Item 07: environment vs easy vs money vs comfort produce distinct, defensible orders."""
    planner = EnergyPlanner(ranking_mode="utility_v2")
    orders = {}
    plans = {}
    for prio in ("money", "environment", "comfort", "easy"):
        plan = planner.generate_plan(_sample_profile(prio))
        plans[prio] = plan
        orders[prio] = [a.id for a in plan.actions]

    # environment MUST differ from easy (was 0/6 identical under rule_v1!)
    assert orders["environment"][:3] != orders["easy"][:3]
    # environment top-1 MUST have verified comparable CO2 quantification!
    top_eco = plans["environment"].actions[0]
    assert "estimated_saving_co2_kg" in top_eco.quantified_fields
    assert top_eco.estimated_saving_co2_kg > 0

    # comfort keeps feasible actions visible while keeping thermal-comfort-loss actions OUT of top-3
    assert "ac_temp_up_1c" in orders["comfort"]
    assert "ac_temp_up_1c" not in orders["comfort"][:3]
    assert "water_bathing_shorter" not in orders["comfort"][:3]

    # Legacy rule_v1 ablation arm still works cleanly for thesis comparison
    legacy_plan = EnergyPlanner(ranking_mode="rule_v1").generate_plan(_sample_profile("comfort"))
    assert "ac_temp_up_1c" not in [a.id for a in legacy_plan.actions]


def test_beijing_drc_2026_tariff_calibration_and_sensitivity():
    prof_tier1 = _sample_profile("money")
    prof_tier1.monthly_electricity_bill = 80.0  # Tier 1 (<240 kWh/mo), matching factors.md protocol
    p_default = EnergyPlanner(ranking_mode="utility_v2", tariff_profile="default").generate_plan(prof_tier1)
    p_drc = EnergyPlanner(ranking_mode="utility_v2", tariff_profile="beijing_drc_2026").generate_plan(prof_tier1)
    shower_def = next(a for a in p_default.actions if a.id == "water_bathing_shorter")
    shower_drc = next(a for a in p_drc.actions if a.id == "water_bathing_shorter")
    # Official 0.4883 tariff yields ~132.97 vs local 0.5469 ~145.56
    assert abs(shower_drc.estimated_saving_cny - 132.97) < 0.1
    assert abs(shower_def.estimated_saving_cny - 145.56) < 0.1


def test_travel_personalized_weights_and_walking_constraint(tmp_path):
    store = ScopedBeliefStore(tmp_path / "travel_belief.db")
    d1 = date(2026, 12, 17)
    ext = extract_beliefs("我优先考虑减碳，而且我步行最多1公里", domain_hint="travel", eval_date=d1)
    apply_extracted_beliefs(store, "u_trv", ext, turn_id="t1", eval_date=d1)
    proj = store.project("u_trv", domain="travel", eval_date=d1, turn_id="t1")

    routes = [
        {"type": "步行", "distance_km": 2.4, "duration_min": 30, "cost_yuan": 0.0, "carbon_kg": 0.0},
        {"type": "地铁", "distance_km": 4.2, "duration_min": 18, "cost_yuan": 4.0, "carbon_kg": 0.14, "line": "地铁1号线(步行300米)"},
        {"type": "自驾", "distance_km": 4.5, "duration_min": 15, "cost_yuan": 18.0, "carbon_kg": 0.85},
    ]
    eligible, excluded, meta = score_travel_routes(routes, projection=proj)
    assert any(e["route_type"] == "步行" and "exceeds_personal_max_walk_km" in e["reason"] for e in excluded)
    assert eligible[0]["type"] == "地铁"
    assert meta["weights"]["carbon"] > meta["weights"]["cost"]


def test_exposure_choice_ledger_separates_exposure_and_independent_choice(tmp_path):
    ledger = ExposureChoiceLedger(tmp_path / "exp.db")
    rec = ledger.log_exposure(
        user_id="u1", domain="energy", strategy="scoped_belief", ranking_mode="utility_v2",
        priority="environment", weights={"cost": 0.15, "carbon": 0.55, "comfort": 0.15, "effort": 0.15},
        full_candidates=["ac_temp_up_1c", "washer_full_load", "ac_clean_filter"],
        excluded=[{"action_id": "washer_full_load", "reason": "already_doing"}],
        feasible=["ac_temp_up_1c", "ac_clean_filter"],
        ranked=["ac_temp_up_1c", "ac_clean_filter"],
        shown_top_k=["ac_temp_up_1c", "ac_clean_filter"],
    )
    assert ledger.record_choice(
        user_id="u1", decision_id=rec.decision_id, choice_status="chosen",
        selected_ids=["ac_temp_up_1c"], independent_choice_ids=["ac_temp_up_1c"],
    )
    rows = ledger.list_records("u1", domain="energy")
    assert len(rows) == 1 and rows[0].independent_choice_ids == ["ac_temp_up_1c"]


# ======================== Pillar 3: Breaking Intention-Behavior Gap ========================


def test_five_stages_10_of_10_pairwise_scaffold_differentiation():
    """Fixes Table 5-8 0/10 collapse: all 10 stage pairs differ in top slot AND functional code."""
    rec_engine = PersonalizedRecommendationEngine()
    outputs = {}
    func_codes = {}
    for stage in STAGES_ORDERED:
        prof = {"eco_profile": {"behavior_stage": stage}}
        sugg = rec_engine.generate_stage_suggestions(
            prof, primary_action_id="washer_full_load", primary_action_title="洗衣机满载再洗", slot_budget=3
        )
        scaf = select_behavior_scaffold(stage=stage, primary_action_id="washer_full_load", primary_action_title="洗衣机满载再洗")
        outputs[stage] = sugg
        func_codes[stage] = scaf["function_code"]

    pairs_diff_top1 = 0
    pairs_diff_func = 0
    for i, s1 in enumerate(STAGES_ORDERED):
        for s2 in STAGES_ORDERED[i + 1:]:
            if outputs[s1][0] != outputs[s2][0]:
                pairs_diff_top1 += 1
            if func_codes[s1] != func_codes[s2]:
                pairs_diff_func += 1
    assert pairs_diff_top1 == 10
    assert pairs_diff_func == 10
    # Verify Action stage is barrier troubleshooting (NOT share results!)
    assert func_codes["行动"] == "diagnose_and_reduce_friction"
    assert "排障" in outputs["行动"][0]
    # Verify Preparation stage generates structured If-Then implementation intention
    prep_scaf = select_behavior_scaffold(stage="准备", primary_action_id="washer_full_load", primary_action_title="洗衣机满载再洗")
    assert prep_scaf["implementation_intention"] is not None
    assert "如果" in prep_scaf["top_slot_suggestion"]


def test_six_barrier_closure_and_elastic_adherence(tmp_path):
    """Family barrier boosts solo actions; comfort barrier triggers step-down; no_opportunity never fails."""
    adapt = diagnose_barriers_and_adapt({"family": 1, "comfort": 1, "forgot": 1}, action_ids=["ac_temp_up_1c", "ac_clean_filter"])
    assert adapt.solo_only_boost is True
    assert adapt.comfort_step_down_penalty is True
    assert adapt.attach_if_then_cue is True
    assert "ac_temp_up_1c" in adapt.step_down_variants

    # Family barrier shifts planner ranking toward solo actions
    planner = EnergyPlanner(ranking_mode="utility_v2")
    p_solo = planner.generate_plan(_sample_profile("balanced"), solo_only_boost=True)
    assert p_solo.actions[0].personalization_rank["autonomy_scope"] == "solo"

    # Elastic adherence & Beta-Bernoulli adaptive difficulty
    events = [
        {"event_id": "e1", "behavior_key": "home_reduce_electricity", "scope": "weekly_window", "kind": "outcome", "source": "user_report", "opportunity_id": "d1", "value": True, "confirmed": True},
        {"event_id": "e2", "behavior_key": "home_reduce_electricity", "scope": "weekly_window", "kind": "outcome", "source": "user_report", "opportunity_id": "d2", "value": True, "confirmed": True},
        {"event_id": "e3", "behavior_key": "home_reduce_electricity", "scope": "weekly_window", "kind": "outcome", "source": "user_report", "opportunity_id": "d3", "value": True, "confirmed": True},
        {"event_id": "e4", "behavior_key": "home_reduce_electricity", "scope": "weekly_window", "kind": "outcome", "source": "user_report", "opportunity_id": "d4", "value": True, "confirmed": True},
    ]
    stretch = compute_adaptive_difficulty(events, behavior_key="home_reduce_electricity")
    assert stretch["band"] == "stretch" and stretch["max_difficulty"] == 3
    step_down = compute_adaptive_difficulty(events, behavior_key="home_reduce_electricity", recent_lapse_barrier="comfort")
    assert step_down["band"] == "step_down" and step_down["max_difficulty"] == 1

    # WeeklyEnergy accepts temporary_barrier and no_opportunity cleanly
    wk = WeeklyEnergy(tmp_path / "wk.db")
    prof_wk = _sample_profile("money")
    prof_wk.user_id = "u_wk"
    plan = planner.generate_plan(prof_wk)
    started = wk.start("u_wk", plan, [plan.actions[0].id])
    res = wk.feedback("u_wk", started["week"]["week_id"], plan.actions[0].id, "no_opportunity", barrier="temporary_barrier")
    assert res["week"]["barriers"]["temporary_barrier"] == 1


# ======================== Pillar 4: Antigravity-Grade Runtime ========================


def test_progressive_skill_router_reduces_tools_and_detects_hybrid():
    router = ProgressiveSkillRouter()
    all_tools = [
        "travel_planning", "knowledge_retrieval", "live_search", "carbon_footprint",
        "carbon_behavior_quantification", "report_export", "household_profile",
        "energy_planner", "energy_action_tracker", "daily_eco_tip",
    ]
    single = router.route("从西单到国贸怎么坐地铁", available_tools=all_tools)
    assert "travel_planning" in single.selected_tools
    assert single.tool_reduction_ratio >= 0.70

    hybrid = router.route("帮我算我家电费节能方案，顺便规划明天从西单到国贸的低碳路线", available_tools=all_tools)
    assert hybrid.is_hybrid is True
    assert {"energy", "travel"} <= set(hybrid.matched_domains)
    assert "energy_planner" in hybrid.selected_tools and "travel_planning" in hybrid.selected_tools


def test_bounded_subagent_runner_parallel_speedup_and_isolation():
    runner = BoundedSubagentRunner(max_workers=3)

    def slow_ok(val):
        time.sleep(0.08)
        return val

    def boom():
        raise RuntimeError("simulated provider error")

    report = runner.run_all([
        SubagentTask("t1", "energy", "energy", lambda: slow_ok("e_ok")),
        SubagentTask("t2", "travel", "travel", lambda: slow_ok("t_ok")),
        SubagentTask("t3", "bad", "general", boom),
    ])
    assert report.succeeded == 2 and report.failed == 1
    assert report.parallel_speedup >= 1.3
    assert report.by_id()["t1"].output == "e_ok"


def test_runtime_v2_hybrid_verify_and_repair_plus_local_recompute(tmp_path):
    rt = AgentRuntimeV2(
        belief_store=ScopedBeliefStore(tmp_path / "b.db"),
        exposure_ledger=ExposureChoiceLedger(tmp_path / "e.db"),
    )
    d1 = date(2026, 12, 17)
    # Seed standing rejection of cycling
    ext0 = extract_beliefs("以后都不要给我推荐骑车", domain_hint="travel", eval_date=d1)
    apply_extracted_beliefs(rt.belief_store, "u_rt", ext0, turn_id="t0", eval_date=d1)

    # Deliberately buggy travel executor that leaks cycling -> Verify catches -> Repair fixes!
    def energy_exec(proj):
        return {"actions": [{"id": "ac_clean_filter", "title": "清洗空调滤网", "source_ref": "standard:clean"}]}

    def buggy_travel_exec(proj):
        return {"recommended": {"type": "骑行", "recommendation_eligible": True}}

    def repair_travel(proj, violations):
        return {"recommended": {"type": "地铁", "recommendation_eligible": True}}

    res = rt.execute_turn(
        user_id="u_rt",
        message="帮我安排家庭节能和明天去国贸的低碳路线",
        executors={"energy": energy_exec, "travel": buggy_travel_exec},
        repair_executors={"travel": repair_travel},
        eval_date=d1,
        stage="准备",
    )
    assert res.route.is_hybrid is True
    assert res.verification.repaired is True
    assert res.verification.passed is True
    assert res.domain_outputs["travel"]["recommended"]["type"] == "地铁"

    # Local dependency recompute: "第二天下雨，不骑车，酒店别变"
    itinerary = {
        "selected_hotel": {"id": "hotel-1", "name": "国贸绿色酒店"},
        "days": [
            {"day": 1, "legs": [{"origin": "A", "destination": "B", "mode": "cycling"}, {"origin": "B", "destination": "H", "mode": "transit"}]},
            {"day": 2, "legs": [{"origin": "H", "destination": "C", "mode": "cycling"}, {"origin": "C", "destination": "D", "mode": "cycling"}]},
        ],
    }
    calls = []

    def leg_fetcher(day_no, leg, excluded):
        calls.append((day_no, leg["origin"], leg["destination"], tuple(excluded)))
        return {**leg, "mode": "transit", "recomputed": True}

    updated, audit = local_dependency_recompute(
        itinerary, affected_days=[2], excluded_modes=["cycling"], keep_hotel=True, leg_fetcher=leg_fetcher
    )
    assert audit["preserved_hotel"] is True
    assert audit["reused_legs"] == 2 and audit["recomputed_legs"] == 2
    assert audit["external_calls_saved"] == 3  # 2 day-1 legs + 1 hotel!
    assert audit["cost_reduction_ratio"] == 0.6
    assert updated["days"][0]["legs"][0]["mode"] == "cycling"
    assert updated["days"][1]["legs"][0]["mode"] == "transit"


def test_reflector_tool_capable_repair():
    class FakeLLM:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return SimpleNamespace(content=json.dumps({
                    "verdict": "incomplete",
                    "critique": "缺少实时路线对比",
                    "revision_hint": "请补充地铁耗时与碳排",
                    "missing_tool": "travel_planning",
                    "missing_tool_args": {"origin": "西单", "destination": "国贸"},
                }))
            return SimpleNamespace(content="已补查真实路线：地铁1号线约22分钟，碳排约0.14kg。")

    executed = []

    def fake_exec(name, args):
        executed.append((name, args))
        return {"success": True, "output": {"recommended": {"type": "地铁", "duration_min": 22}}}

    msgs = [{"role": "user", "content": "从西单到国贸怎么走"}]
    final, verdict, revised = reflect_and_revise(
        FakeLLM(), "从西单到国贸怎么走", "建议坐地铁", [{"name": "daily_eco_tip", "success": True, "output": {}}],
        msgs, tool_executor=fake_exec, allowed_tools={"travel_planning"},
    )
    assert verdict == "incomplete" and revised is True
    assert executed == [("travel_planning", {"origin": "西单", "destination": "国贸"})]
    assert "22分钟" in final
