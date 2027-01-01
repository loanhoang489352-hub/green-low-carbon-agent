"""End-to-end isolated unit & lifecycle tests for U1-A / U2-A / U3-A / U4-A staged redesign."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import pytest

from agent.trace import Trace
from agent.travel.harness import (
    TravelHarness,
    confirm_travel_route_with_harness,
)
from agent.travel.route_handler import _render_routes
from agent.travel.skills import TravelHarnessContext
from agent.travel.presentation import presentation_snapshot
from agent.travel_reporter import TravelHTMLReporter
from tests.test_energy_fast_response import energy_agent


def _routes():
    return [
        {
            "type": "地铁",
            "line": "地铁1号线",
            "distance_km": 8.2,
            "duration_min": 24,
            "cost_yuan": 4.0,
            "carbon_kg": 0.28,
            "score": 0.88,
            "recommendation_eligible": True,
            "score_breakdown": {"carbon": 0.9, "cost": 0.85, "duration": 0.8, "weather": 1.0},
            "carbon_boundary": "tank_to_wheel",
            "carbon_unit": "kgCO2",
            "carbon_factor_unit": "kgCO2/pkm",
            "carbon_factor_version": "ccg2022-f1-r2",
            "carbon_reference_scope": "beijing_2018",
        },
        {
            "type": "骑行",
            "distance_km": 7.5,
            "duration_min": 29,
            "cost_yuan": 1.5,
            "carbon_kg": 0.0,
            "score": 0.82,
            "recommendation_eligible": True,
            "score_breakdown": {"carbon": 1.0, "cost": 0.95, "duration": 0.7, "weather": 0.9},
            "carbon_boundary": "tank_to_wheel",
            "carbon_unit": "kgCO2",
            "carbon_factor_unit": "kgCO2/pkm",
            "carbon_factor_version": "ccg2022-f1-r2",
            "carbon_reference_scope": "beijing_2018",
        },
        {
            "type": "自驾",
            "distance_km": 9.4,
            "duration_min": 22,
            "cost_yuan": 18.0,
            "carbon_kg": 1.65,
            "score": 0.41,
            "recommendation_eligible": True,
            "score_breakdown": {"carbon": 0.2, "cost": 0.3, "duration": 0.9, "weather": 1.0},
            "carbon_boundary": "tank_to_wheel",
            "carbon_unit": "kgCO2",
            "carbon_factor_unit": "kgCO2/pkm",
            "carbon_factor_version": "ccg2022-f1-r2",
            "carbon_reference_scope": "beijing_2018",
        },
    ]


def test_energy_draft_vs_confirmed_vs_post_action_lifecycle(energy_agent, tmp_path):
    # Stage 2: draft (default Turn 1)
    draft = energy_agent._handle_energy_planning(
        "u-stage", "制定家庭节能方案", "conv-1", None, final_report=False, plan_stage="draft"
    )
    assert draft.personalization_info["plan_stage"] == "draft"
    assert draft.tool_result["energy"]["plan_stage"] == "draft"
    assert draft.tool_result["energy"]["plan_status"] == "draft"
    assert draft.personalization_info["energy_plan"]["status"] == "draft"
    # Zero premature action-closure or HTML report on draft!
    assert "behavior_scaffold" not in draft.personalization_info
    assert "belief_projection" not in draft.personalization_info
    assert draft.personalization_info["html_report_url"] is None
    assert "确认方案并生成完整报告" in draft.suggestions

    # Stage 3: confirmed
    confirmed = energy_agent._handle_energy_planning(
        "u-stage", "确认方案并生成完整家庭节能报告", "conv-1", None, final_report=True, plan_stage="confirmed"
    )
    assert confirmed.personalization_info["plan_stage"] == "confirmed"
    assert confirmed.tool_result["energy"]["plan_stage"] == "confirmed"
    assert confirmed.tool_result["energy"]["plan_status"] == "active"
    assert confirmed.personalization_info["energy_plan"]["status"] == "active"
    assert isinstance(confirmed.personalization_info.get("behavior_scaffold"), dict)
    assert isinstance(confirmed.personalization_info.get("belief_projection"), dict)
    assert confirmed.personalization_info["html_report_url"]
    assert "补充精算信息" not in confirmed.message

    # Stage 4: post_action
    post = energy_agent._handle_energy_planning(
        "u-stage", "空调调高一度怕热影响舒适", "conv-1", None, final_report=False, plan_stage="post_action"
    )
    assert post.personalization_info["plan_stage"] == "post_action"
    assert post.tool_result["energy"]["plan_stage"] == "post_action"
    assert isinstance(post.personalization_info.get("behavior_scaffold"), dict)


def test_energy_handler_persists_scoped_beliefs_with_fixed_can_save_order(energy_agent, monkeypatch, tmp_path):
    from user_profile.belief_ledger import ScopedBeliefStore

    db_path = tmp_path / "beliefs_energy.db"
    monkeypatch.setattr(
        "user_profile.belief_ledger.ScopedBeliefStore",
        lambda *a, **kw: ScopedBeliefStore(db_path=db_path),
    )
    res = energy_agent._handle_energy_planning(
        "u-belief", "我家以后都不想调高空调温度，保持舒适优先", "conv-b", None,
        final_report=True, plan_stage="confirmed",
    )
    proj = res.personalization_info.get("belief_projection") or {}
    # ScopedBeliefStore must actually have saved the extracted belief event (previously silently dropped!)
    assert proj.get("stored_event_count", 0) >= 1


def test_travel_intake_and_choosing_never_leak_scaffold_or_draft_html(monkeypatch, tmp_path):
    import paths
    monkeypatch.setattr(paths, "REPORTS_DIR", tmp_path / "reports")

    # 1. location_required error turn (intake) -> ZERO scaffold, ZERO HTML
    err_resp = SimpleNamespace(
        message="请授权当前位置或填写出发地点。",
        intent="travel_planning",
        tool_result={"request_kind": "route", "travel_stage": "intake", "error_category": "location_required", "routes": []},
        personalization_info={},
    )
    out_err = TravelHarness().execute(
        TravelHarnessContext(user_id="u1", conversation_id="c1", message="从当前位置去国贸", route_runner=lambda _c: err_resp)
    )
    assert out_err.personalization_info["travel_stage"] == "intake"
    assert "behavior_scaffold" not in out_err.personalization_info
    assert "html_report_url" not in out_err.personalization_info
    assert not list((tmp_path / "reports").rglob("*.html"))

    # 2. Multi-day attraction selection (choosing) -> ZERO scaffold, ZERO draft HTML!
    stop_resp = SimpleNamespace(
        message="**第1天 · 第1站** 请先选定具体地点。",
        intent="travel_planning",
        tool_result={
            "request_kind": "itinerary",
            "travel_stage": "choosing",
            "destination_city": "南京",
            "itinerary": {
                "schema_version": 1,
                "choice_stage": "stop",
                "days": [{"day": 1, "city": "南京", "requested_places": ["中山陵"], "places": []}],
                "coverage": {"partial": True},
            },
        },
        personalization_info={},
        _public_plan_final=False,
    )
    out_stop = TravelHarness().execute(
        TravelHarnessContext(
            user_id="u1", conversation_id="c1", message="南京2日游",
            request_kind="itinerary", itinerary_runner=lambda _c: stop_resp,
        )
    )
    assert out_stop.personalization_info["travel_stage"] == "choosing"
    assert "behavior_scaffold" not in out_stop.personalization_info
    assert "html_report_url" not in out_stop.personalization_info
    assert not list((tmp_path / "reports").rglob("*.html"))

    # 3. Initial intra-city route comparison (choosing) -> ZERO scaffold, ZERO HTML!
    routes = _routes()
    choose_resp = SimpleNamespace(
        message=_render_routes({"routes": routes, "recommended": routes[0], "weather": {"description": "晴", "temp_c": 22, "cycling_ok": True}}, "北京西单", "北京国贸"),
        intent="travel_planning",
        tool_result={
            "request_kind": "route",
            "travel_stage": "choosing",
            "origin": "北京西单",
            "destination": "北京国贸",
            "routes": routes,
            "recommended": routes[0],
            "weather": {"description": "晴", "temp_c": 22, "cycling_ok": True},
        },
        personalization_info={},
    )
    out_choose = TravelHarness().execute(
        TravelHarnessContext(user_id="u1", conversation_id="c1", message="从北京西单到北京国贸", route_runner=lambda _c: choose_resp)
    )
    assert out_choose.personalization_info["travel_stage"] == "choosing"
    assert out_choose.personalization_info["travel_harness"]["gates_passed"] is True
    assert "behavior_scaffold" not in out_choose.personalization_info
    assert "html_report_url" not in out_choose.personalization_info
    assert not list((tmp_path / "reports").rglob("*.html"))
    # Headline recommendation comes BEFORE route list and contains NO raw debug [碳:.. brackets!
    assert out_choose.message.index("🌟 **推荐") < out_choose.message.index("1. **地铁**")
    assert "[碳:" not in out_choose.message


def test_travel_route_confirm_unlocks_confirmed_closure_and_verified_html(monkeypatch, tmp_path):
    import paths
    monkeypatch.setattr(paths, "REPORTS_DIR", tmp_path / "reports")
    routes = _routes()
    pending = {
        "user_id": "u-confirm",
        "conversation_id": "c-confirm",
        "tool_result": {
            "request_kind": "route",
            "travel_stage": "choosing",
            "origin": "北京西单",
            "destination": "北京国贸",
            "routes": routes,
            "recommended": routes[0],
            "weather": {"description": "晴", "temp_c": 22, "cycling_ok": True},
        },
    }
    fake_agent = SimpleNamespace(profile_manager=SimpleNamespace(get_profile=lambda *a, **kw: {}))
    out = confirm_travel_route_with_harness(
        fake_agent, "u-confirm", "c-confirm", pending,
        requested_mode="地铁", trace=Trace(), response_factory=lambda **kw: SimpleNamespace(**kw),
    )
    assert out.personalization_info["travel_stage"] == "confirmed"
    assert out.tool_result["travel_stage"] == "confirmed"
    assert out.tool_result["confirmed_route"] == "地铁"
    assert out.personalization_info["travel_harness"]["gates_passed"] is True
    assert "地铁" in out.personalization_info["behavior_scaffold"]["if_then_plan"]["action"]
    assert "北京西单" in out.personalization_info["behavior_scaffold"]["if_then_plan"]["cue"]
    assert out.personalization_info.get("html_report_url", "").startswith("/api/reports/by-user/u-confirm/")
    html_files = list((tmp_path / "reports").rglob("*.html"))
    assert len(html_files) == 1
    assert "6/6" in html_files[0].read_text(encoding="utf-8")


def test_travel_reporter_never_fakes_green_gates_when_unverified_or_failed():
    tr = {
        "request_kind": "route",
        "origin": "北京西单",
        "destination": "北京国贸",
        "routes": _routes(),
        "recommended": _routes()[0],
    }
    html_unverified, audit = TravelHTMLReporter().render_travel_plan(tool_result=tr, harness_report=None)
    assert audit["passed"] is True
    assert "6/6 门禁全过" not in html_unverified

    html_failed, _ = TravelHTMLReporter().render_travel_plan(
        tool_result=tr,
        harness_report={
            "gates": {
                "G1_evidence_integrity": True,
                "G2_weather_and_scope_safety": True,
                "G3_carbon_boundary_honesty": False,
                "G4_privacy_and_ownership": True,
                "G5_ranking_consistency": True,
                "G6_delivery_completeness": True,
            }
        },
    )
    assert "6/6 门禁全过" not in html_failed


def test_presentation_snapshot_preserves_staged_fields():
    snap = presentation_snapshot({
        "intent": "travel_planning",
        "tool_result": {
            "request_kind": "route",
            "travel_stage": "confirmed",
            "confirmed_route": "地铁",
            "origin": "北京西单",
            "destination": "北京国贸",
            "routes": _routes(),
        },
    })
    assert snap["tool_result"]["travel_stage"] == "confirmed"
    assert snap["tool_result"]["confirmed_route"] == "地铁"

    esnap = presentation_snapshot({
        "intent": "energy_planning",
        "tool_result": {
            "request_kind": "energy",
            "energy": {
                "schema_version": 1,
                "plan_stage": "confirmed",
                "plan_status": "active",
                "plan_id": "plan-123",
                "title": "家庭节能行动方案",
            },
        },
    })
    assert esnap["tool_result"]["energy"]["plan_stage"] == "confirmed"
    assert esnap["tool_result"]["energy"]["plan_status"] == "active"
    assert esnap["tool_result"]["energy"]["plan_id"] == "plan-123"
