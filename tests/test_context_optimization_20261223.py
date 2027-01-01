"""Targeted regression tests for 2026-12-23 live conversation context & continuity fixes."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import pytest


def test_adaptive_history_budget_keeps_early_intake_turns_under_4800_tokens():
    """F1: 12 short slot/selection turns must NOT prematurely fold turns 1-5 when <4800 tokens."""
    from agent.context_compactor import (
        MODERN_HISTORY_BUDGET_TOKENS,
        MODERN_KEEP_TURNS,
        history_metrics,
        prepare_history,
    )

    history = []
    pairs = [
        ("我要去南京两日游", "打算哪天出发？可以写相对时间或具体日期。"),
        ("明天", "你从哪里出发？填个车站或小区名就行。"),
        ("北京南站", "住宿怎么安排：南京住哪个片区，还是要我帮你挑几个候选？"),
        ("请推荐", "这趟旅行想怎么逛？先选一个方向，再逐站确认。"),
        ("我选低碳高效城市游，每晚预算350元", "第1天 · 第1站 请确认是否去中山陵。"),
        ("确认第1天第1站：中山陵", "已选中山陵。第1天 · 第2站 请确认是否去明孝陵。"),
        ("确认第1天第2站：明孝陵", "已选明孝陵。第1天 · 第3站 请确认是否去夫子庙。"),
        ("确认第1天第3站：夫子庙", "已选夫子庙。第2天 · 第1站 请确认是否去南京博物院。"),
        ("确认第2天第1站：南京博物院", "已选南京博物院。第2天 · 第2站 请确认是否去总统府。"),
        ("确认第2天第2站：总统府", "已选总统府。第2天 · 第3站 请确认是否去玄武湖公园。"),
        ("确认第2天第3站：玄武湖公园", "请在住宿候选中选择一家酒店。"),
    ]
    for u, a in pairs:
        history.append({"role": "user", "content": u})
        history.append({"role": "assistant", "content": a})

    prepared = prepare_history(
        history,
        current_user_message="我选择住宿候选：新街口低碳酒店",
        keep_turns=MODERN_KEEP_TURNS,
        budget_tokens=MODERN_HISTORY_BUDGET_TOKENS,
        query="我选择住宿候选：新街口低碳酒店",
    )
    metrics = history_metrics(prepared, history, budget_tokens=MODERN_HISTORY_BUDGET_TOKENS)
    assert metrics["estimated_history_tokens"] <= MODERN_HISTORY_BUDGET_TOKENS
    assert metrics["folded_message_count"] == 0
    assert any("我要去南京两日游" in m["content"] for m in prepared if m["role"] == "user")
    assert any("北京南站" in m["content"] for m in prepared if m["role"] == "user")


def test_adaptive_history_budget_still_folds_when_exceeding_4800_tokens():
    """F1 guard: verbose 14-round dialogue exceeding 4800 tokens still folds older rounds."""
    from agent.context_compactor import (
        MODERN_HISTORY_BUDGET_TOKENS,
        MODERN_KEEP_TURNS,
        history_metrics,
        prepare_history,
    )

    history = []
    for idx in range(14):
        history.append({"role": "user", "content": f"第{idx+1}轮详细约束：" + "低碳节能与出行安排细节说明" * 28})
        history.append({"role": "assistant", "content": f"第{idx+1}轮详细方案：" + "核验数据与分段路线分析内容" * 32})

    prepared = prepare_history(
        history,
        current_user_message="继续下一步",
        keep_turns=MODERN_KEEP_TURNS,
        budget_tokens=MODERN_HISTORY_BUDGET_TOKENS,
        query="继续下一步",
    )
    metrics = history_metrics(prepared, history, budget_tokens=MODERN_HISTORY_BUDGET_TOKENS)
    assert metrics["estimated_history_tokens"] <= MODERN_HISTORY_BUDGET_TOKENS
    assert metrics["folded_message_count"] > 0
    assert metrics["summary_message_count"] == 1


def test_energy_intake_direct_use_and_clarification_followup():
    """F2: '直接使用' exits energy intake, and '按现有信息使用这份节能方案' resolves clarification."""
    from agent.energy.intake import intake_reply_control, is_skip_message
    from agent.routing.state_machine import DialogStateMachine

    for phrase in ("直接使用", "直接用这份节能方案", "按现有信息使用这份节能方案", "先不补充了", "先用现有方案"):
        assert is_skip_message(phrase), phrase
        assert intake_reply_control("home_size_sqm", phrase) == "skip", phrase

    sm = DialogStateMachine()
    clarify_state = {
        "active_domain": "energy",
        "energy_plan_stage": "draft",
        "last_requests": {"energy": "我想做个性化家庭节能规划，先给我可执行的建议。"},
        "last_decision": {
            "domain": "energy",
            "act": "clarify",
            "intent": "unknown",
            "message": "补充精算信息",
            "question": "你是想直接按现有信息使用这份节能方案，还是仍要补充某项精算信息？",
        },
        "task_stack": [{"domain": "energy", "status": "active"}],
    }
    d1 = sm.handle("按现有信息使用这份节能方案", clarify_state)
    assert d1 is not None
    assert d1.domain == "energy" and d1.intent == "energy_planning" and d1.act == "plan"

    d2 = sm.control("直接使用", clarify_state)
    assert d2 is not None
    assert d2.domain == "energy" and d2.intent == "energy_planning"

    d3 = sm.handle("继续补充精算信息", clarify_state)
    assert d3 is not None
    assert d3.domain == "energy" and d3.intent == "energy_planning" and d3.act == "update"


def test_active_route_mode_exclusion_and_route_to_itinerary_pivot():
    """F3: '今天不想骑行' continues active route; '在那边玩两天' pivots destination city to itinerary."""
    from agent.routing.state_machine import DialogStateMachine
    from agent.travel.state import continuation_demand

    route_state = {
        "active_domain": "travel",
        "task_envelopes": {
            "travel": {
                "task_id": "t_route_1",
                "version": 1,
                "domain": "travel",
                "status": "active",
                "goal": "从新街口到玄武湖怎么走",
                "request_state": {
                    "schema_version": 1,
                    "kind": "route",
                    "origin": "新街口",
                    "origin_kind": "place",
                    "destination": "南京",
                    "city": "南京",
                    "days": None,
                    "mode": "all",
                    "sources": {
                        "origin": {"source": "user_request", "status": "provided"},
                        "destination": {"source": "user_request", "status": "provided"},
                    },
                },
            }
        },
    }
    cont = continuation_demand(route_state, "今天不想骑行")
    assert cont is not None
    assert cont.domain == "travel" and cont.act == "update" and cont.intent == "travel_planning"
    assert cont.rule == "travel_mode_constraint"

    sm = DialogStateMachine()
    piv = sm.handle("在那边玩两天", route_state)
    assert piv is not None
    assert piv.domain == "travel" and piv.act == "plan" and piv.intent == "travel_planning"
    assert piv.rule == "route_to_itinerary_pivot"
    assert "南京" in piv.message and "2天" in piv.message


def test_same_conversation_same_city_inherits_explicit_public_slots_only():
    """F4: Re-planning the same city in the same conversation inherits explicit public slots, never cross-city or current GPS."""
    from agent.routing.demand import Demand, advance_state
    from agent.travel.intake import apply_values, compute_queue

    d_first = Demand(domain="travel", act="plan", relation="new", intent="travel_planning", message="我要去南京两日游")
    state = advance_state({}, d_first, "我要去南京两日游")
    task = state["task_envelopes"]["travel"]
    task["user_id"] = "u_ctx1"
    task["conversation_id"] = "c_ctx1"
    task = apply_values(
        task,
        {
            "days": 2,
            "trip_date": "2026-12-25",
            "origin": "北京南站",
            "origin_kind": "place",
            "accommodation_request": "推荐",
        },
        request=task["request_state"],
        source="user_request",
    )
    state["task_envelopes"]["travel"] = task

    # Same city in same conversation -> inherits trip_date, origin, accommodation_request
    d_replan = Demand(domain="travel", act="plan", relation="new", intent="travel_planning", message="我要去南京两日游")
    state_same = advance_state(state, d_replan, "我要去南京两日游")
    req_same = state_same["task_envelopes"]["travel"]["request_state"]
    assert req_same["origin"] == "北京南站"
    assert req_same["trip_date"] == "2026-12-25"
    assert req_same["accommodation_request"] == "推荐"
    assert compute_queue(req_same) == []

    # Different city -> must NOT inherit lodging or assume wrong city
    d_other = Demand(domain="travel", act="plan", relation="new", intent="travel_planning", message="我要去杭州两日游")
    state_other = advance_state(state, d_other, "我要去杭州两日游")
    req_other = state_other["task_envelopes"]["travel"]["request_state"]
    assert req_other["city"] == "杭州"
    assert not req_other.get("accommodation_request")

    # Private 'current' origin -> must NEVER be inherited silently into a new trip envelope
    state_gps = deepcopy(state)
    state_gps["task_envelopes"]["travel"]["request_state"]["origin"] = "当前位置"
    state_gps["task_envelopes"]["travel"]["request_state"]["origin_kind"] = "current"
    state_gps_next = advance_state(state_gps, d_replan, "我要去南京两日游")
    assert not state_gps_next["task_envelopes"]["travel"]["request_state"].get("origin")


def test_post_cancel_trip_style_switch_recovers_from_flexible_state():
    """F5: Switching style via '改选低碳高效城市游' after flexible commit updates style cleanly."""
    from agent.routing.demand import advance_state
    from agent.travel.itinerary import itinerary_turn
    from agent.travel.styles import choice

    assert choice("改选低碳高效城市游") == "compact"
    assert choice("换成生态自然轻旅行") == "nature"
    assert choice("改选自由组合") == "flexible"

    state = {
        "active_domain": "travel",
        "task_envelopes": {
            "travel": {
                "task_id": "t_style_1",
                "version": 4,
                "user_id": "u1",
                "conversation_id": "c1",
                "domain": "travel",
                "status": "active",
                "task_kind": "itinerary",
                "goal": "我要去南京两日游",
                "request_state": {
                    "schema_version": 1,
                    "kind": "itinerary",
                    "city": "南京",
                    "destination": "南京",
                    "days": 2,
                    "origin": "北京南站",
                    "origin_kind": "place",
                },
                "itinerary": {
                    "schema_version": 1,
                    "base_city": "南京",
                    "duration_days": 2,
                    "origin": "北京南站",
                    "origin_kind": "place",
                    "trip_style": "flexible",
                    "day_stops": {},
                    "day_suggestions": {},
                    "confirmed_places": {},
                    "patches": [],
                    "evidence": {},
                },
            }
        },
    }
    demand = itinerary_turn(state, "改选低碳高效城市游，每晚预算380元", user_id="u1", conversation_id="c1")
    assert demand is not None
    assert demand.rule == "itinerary_style_switch"
    next_state = advance_state(state, demand, "改选低碳高效城市游，每晚预算380元")
    itin = next_state["task_envelopes"]["travel"]["itinerary"]
    assert itin["trip_style"] == "compact"
    assert itin["nightly_limit"] == 380


def test_lossless_presentation_polyline_dedup_and_rehydration():
    """F6: >512 KiB confirmed itinerary with duplicate polyline/geometry_segments fits under 512 KiB losslessly."""
    from agent.travel.presentation import (
        PRESENTATION_MAX_BYTES,
        presentation_snapshot,
        rehydrate_presentation,
    )

    segs = [f"118.{7000 + i % 900:04d},32.{1000 + i % 800:04d};118.{7100 + i % 800:04d},32.{1100 + i % 700:04d}" for i in range(45)]
    # Repeat coordinates so one intercity route polyline is ~158 KB (matching live a087199e T12 ~776 KB raw total)
    dense_segs = [";".join([s] * 100) for s in segs]
    dense_poly = ";".join(dense_segs)
    assert len(dense_poly) > 150_000

    route_driving = {
        "type": "自驾",
        "duration_min": 620,
        "distance_km": 1020.5,
        "cost_yuan": 780.0,
        "carbon_kg": 195.2,
        "polyline": dense_poly,
        "geometry_segments": list(dense_segs),
        "recommendation_eligible": True,
    }
    leg_segs = [";".join(["118.8481,32.0617;118.8523,32.0649"] * 32) for _ in range(8)]
    leg_poly = ";".join(leg_segs)
    leg_route = {
        "type": "公交+地铁",
        "duration_min": 35,
        "distance_km": 8.4,
        "cost_yuan": 4.0,
        "carbon_kg": 0.32,
        "polyline": leg_poly,
        "geometry_segments": list(leg_segs),
        "recommendation_eligible": True,
    }
    tool_result = {
        "request_kind": "itinerary",
        "travel_stage": "confirmed",
        "origin": "北京南站",
        "destination": "南京",
        "itinerary": {
            "schema_version": 1,
            "arrival_plan": {
                "origin": "北京南站",
                "destination": "南京",
                "status": "verified",
                "routes": [deepcopy(leg_route), deepcopy(route_driving)],
                "recommended": deepcopy(leg_route),
            },
            "days": [
                {
                    "day": 1,
                    "city": "南京",
                    "places": [{"id": "p1", "name": "中山陵", "lng": 118.848, "lat": 32.061, "status": "verified"}],
                    "legs": [
                        {"origin": "中山陵", "destination": "明孝陵", "status": "verified", "routes": [deepcopy(leg_route) for _ in range(4)], "recommended": deepcopy(leg_route)},
                        {"origin": "明孝陵", "destination": "夫子庙", "status": "verified", "routes": [deepcopy(leg_route) for _ in range(4)], "recommended": deepcopy(leg_route)},
                    ],
                },
                {
                    "day": 2,
                    "city": "南京",
                    "places": [{"id": "p2", "name": "玄武湖公园", "lng": 118.798, "lat": 32.075, "status": "verified"}],
                    "legs": [
                        {"origin": "玄武湖公园", "destination": "南京博物院", "status": "verified", "routes": [deepcopy(leg_route) for _ in range(4)], "recommended": deepcopy(leg_route)},
                    ],
                },
            ],
        },
    }
    raw_size = len(json.dumps(tool_result, ensure_ascii=False).encode("utf-8"))
    assert raw_size > PRESENTATION_MAX_BYTES

    snap = presentation_snapshot({"intent": "travel_planning", "tool_result": tool_result})
    assert snap is not None
    assert snap.get("presentation_status") is None
    stored_bytes = len(json.dumps(snap, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert stored_bytes <= PRESENTATION_MAX_BYTES

    restored = rehydrate_presentation(snap)
    restored_driving = restored["tool_result"]["itinerary"]["arrival_plan"]["routes"][1]
    assert restored_driving["polyline"] == dense_poly
    assert restored_driving["geometry_segments"] == dense_segs


def test_codex_memory_contextual_milestone_and_tier0_activation(tmp_path: Path, monkeypatch):
    """F7: Confirmed plan records public contextual milestone and activates tier0_summary across turns."""
    import memory.codex_memory as cm

    monkeypatch.setattr(cm, "can_write_memory", lambda uid: True)
    svc = cm.CodexMemoryService(db_path=tmp_path / "cognitive_memory.db")

    captured = svc.capture_turn_memory(
        user_id="user_mem_ctx23",
        conversation_id="conv_mem_1",
        user_message="我选择住宿候选：新街口酒店",
        assistant_message="行程已全部确认。",
        domain="travel",
        intent="travel_planning",
        personalization={
            "travel_stage": "confirmed",
            "travel_request": {"kind": "itinerary", "city": "南京", "days": 2, "mode": "all"},
        },
        allow_async_llm=False,
        turn_id="run_mem_1",
    )
    assert any(item["kind"] == "milestone" and "南京2天低碳行程" in item["content"] for item in captured)

    recalled = svc.recall_for_turn("user_mem_ctx23", "下次周末去哪玩比较好", domain="travel")
    assert recalled["tier0_summary"] != ""
    assert "南京2天低碳行程" in recalled["tier0_summary"]
    assert "仅作背景参考" in recalled["tier0_summary"]
