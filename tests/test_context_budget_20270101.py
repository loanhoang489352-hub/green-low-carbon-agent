"""Unified context projection, domain profile selection, and request budget guard tests (CE-3.1~3.3)."""
from __future__ import annotations

import json
import time

from agent.context_budget import ContextBudgetPlan, estimate_request_tokens, guard_model_request
from agent.context_pack import build_context_pack
from agent.routing.task_context import minimal_task_projection, task_prompt_message
from user_profile.domains import profile_memory_context, resolve_profile_domains


def _sample_profile():
    return {
        "updated_at": "2027-01-01T00:00:00Z",
        "basic_info": {"region": "西安", "_evidence": {"region": {"value": "西安", "source": "user_form", "status": "confirmed"}}},
        "behavior_profile": {
            "travel_habits": {
                "commute_mode": "subway",
                "commute_distance_km": 12,
                "_evidence": {
                    "commute_mode": {"value": "subway", "source": "chat_explicit", "status": "confirmed"},
                    "commute_distance_km": {"value": 12, "source": "chat_explicit", "status": "confirmed"},
                },
            },
            "home_energy_usage": {
                "family_size": 4,
                "home_size_sqm": 115,
                "monthly_electricity_bill": 280,
                "_evidence": {
                    "family_size": {"value": 4, "source": "chat_explicit", "status": "confirmed"},
                    "home_size_sqm": {"value": 115, "source": "user_form", "status": "confirmed"},
                    "monthly_electricity_bill": {"value": 280, "source": "user_form", "status": "confirmed"},
                },
            },
        },
    }


def _travel_state_with_unmatched():
    places = [
        {"place_index": 1, "id": "p1", "name": "合成公园", "city": "西安", "status": "verified",
         "selection_status": "user_confirmed", "provenance": "user_confirmation"},
        {"place_index": 2, "id": "p2", "name": "合成博物馆", "city": "西安", "status": "verified",
         "selection_status": "user_confirmed", "provenance": "user_confirmation"},
    ]
    day = {
        "day": 1, "city": "西安", "observed_at": time.time(),
        "requested_places": ["合成公园", "合成博物馆", "大唐不夜城"],
        "places": places,
        "unresolved_places": [{"name": "大唐不夜城", "place_index": 3, "status": "unmatched", "candidate_alternatives": []}],
    }
    journey = {
        "days": [day], "choice_stage": "stop", "task_id": "trip-ctx", "task_version": 5,
        "coverage": {"places_verified": 2, "partial": True},
    }
    task = {
        "domain": "travel", "status": "active", "goal": "西安一日游",
        "updates": ["把第1天第3站改为大唐不夜城"],
        "user_id": "u1", "conversation_id": "c1", "version": 5, "task_id": "trip-ctx",
        "itinerary": {"base_city": "西安", "duration_days": 1, "journey": journey,
                      "confirmed_places": {"1": {"1": places[0], "2": places[1]}}},
    }
    return {"active_domain": "travel", "task_envelopes": {"travel": task}}


def test_unified_minimal_task_projection_exposes_confirmed_stops_and_unmatched_reason():
    state = _travel_state_with_unmatched()
    proj = minimal_task_projection(state, "travel", user_id="u1", conversation_id="c1")
    assert proj is not None
    assert proj["plan_state"]["confirmed_names"] == ["合成公园", "合成博物馆"]
    assert proj["plan_state"]["pending_operation"]["target_name"] == "大唐不夜城"
    assert proj["plan_state"]["pending_operation"]["status"] == "unmatched"
    assert proj["plan_state"]["pending_operation"]["action"] == "verify_stop"

    # Even under a tight 1000-char task_prompt_message budget, plan_state stays visible
    msg = task_prompt_message(state, "travel", user_id="u1", conversation_id="c1", max_chars=1000)
    assert msg is not None
    payload = json.loads(msg["content"].rsplit("\n", 1)[-1])
    assert payload["plan_state"]["confirmed_names"] == ["合成公园", "合成博物馆"]
    assert payload["plan_state"]["pending_operation"]["status"] == "unmatched"


def test_domain_profile_selection_filters_travel_and_supports_energy_alias():
    profile = _sample_profile()
    assert resolve_profile_domains("energy") == ("home_energy",)
    assert resolve_profile_domains("travel") == ("travel",)

    travel_ctx = profile_memory_context(profile, domain="travel")
    assert "travel" in travel_ctx["confirmed"]
    assert travel_ctx["confirmed"]["travel"]["commute_mode"] == "subway"
    assert "home_energy" not in travel_ctx["confirmed"]
    assert "family_size" not in json.dumps(travel_ctx, ensure_ascii=False)
    assert "home_size_sqm" not in json.dumps(travel_ctx, ensure_ascii=False)

    energy_ctx = profile_memory_context(profile, domain="energy")
    assert "home_energy" in energy_ctx["confirmed"]
    assert energy_ctx["confirmed"]["home_energy"]["family_size"] == 4
    assert "travel" not in energy_ctx["confirmed"]


def test_ce_3_1_budget_guard_accounts_for_tools_and_preserves_task_and_skill_constraints():
    """CE-3.1: Final request budget includes tools/system/ContextPack/history and preserves hard constraints."""
    tight_plan = ContextBudgetPlan(
        model_window_tokens=1600,
        output_reserve_tokens=400,
        safety_tokens=200,
        next_growth_tokens=0,
        input_budget_tokens=900,
        trigger_tokens=900,
        target_tokens=675,
        history_budget_tokens=400,
        pack_max_chars=1600,
    )
    task_msg = task_prompt_message(_travel_state_with_unmatched(), "travel", user_id="u1", conversation_id="c1")
    pack = build_context_pack(
        user_id="u1", conversation_id="c1",
        task=task_msg,
        profile=profile_memory_context(_sample_profile(), domain="travel"),
        knowledge={"content": "公共背景资料" * 200, "sources": []},
    )
    skill_constraint = {
        "role": "system",
        "content": "[本轮按需加载技能指引]\n[low_carbon_travel] 严禁推荐雨雪骑行，缺失碳排不得填0。",
    }
    long_history = [
        {"role": "user", "content": f"较早历史消息第{i}轮：" + "冗余上下文内容" * 35}
        if i % 2 == 0 else
        {"role": "assistant", "content": f"较早回复第{i}轮：" + "冗余回复内容" * 35}
        for i in range(12)
    ]
    tools = [
        {"type": "function", "function": {"name": "travel_planning", "description": "规划低碳路线" * 15,
                                          "parameters": {"type": "object", "properties": {"origin": {"type": "string"}}}}}
    ]
    messages = [
        {"role": "system", "content": "你是绿色低碳智能体。"},
        *pack.messages(),
        *long_history,
        skill_constraint,
        {"role": "user", "content": "继续核验第3站大唐不夜城"},
    ]
    before = estimate_request_tokens(messages, tools=tools)
    assert before["tools_tokens"] > 0
    assert before["total_input_tokens"] > tight_plan.input_budget_tokens

    guarded, report = guard_model_request(messages, tools=tools, budget_plan=tight_plan)
    assert report["trimmed"] is True
    assert report["within_budget"] is True
    assert report["after_tokens"] <= tight_plan.input_budget_tokens
    assert report["output_reserve_tokens"] == 400
    joined = "\n".join(m["content"] for m in guarded)
    # Active task core constraints and activated skill hard constraints MUST survive compaction/trimming
    assert "大唐不夜城" in joined
    assert "合成公园" in joined
    assert "严禁推荐雨雪骑行" in joined
    assert guarded[-1]["content"] == "继续核验第3站大唐不夜城"
