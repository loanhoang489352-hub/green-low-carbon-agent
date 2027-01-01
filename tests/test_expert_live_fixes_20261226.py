"""Regression tests for 2026-12-26 expert-mode live fixes (multi-turn itinerary intake, cycling leak, pure recall, route copy, energy report polish)."""
from __future__ import annotations

import json
import logging
from types import SimpleNamespace


def test_multi_turn_itinerary_intake_synthesizes_prompt_and_retries_non_json():
    """P0: Form-fill turn ('北京南站') synthesizes full itinerary prompt & retries once if LLM returns 16-token non-JSON."""
    from agent.travel.handler import ItineraryHandler, ItineraryServices, ItineraryWork
    from agent.domain_execution import DomainInvocation

    prompts_seen: list[str] = []

    def fake_generate(prompt: str, ctx):
        prompts_seen.append(prompt)
        if len(prompts_seen) == 1:
            return "好的，北京南站已记录。"
        return json.dumps({
            "schema_version": 1,
            "days": [
                {
                    "day": 1,
                    "city": "南京",
                    "stops": [
                        {"name": "南京博物院", "stay_minutes": 120},
                        {"name": "夫子庙", "stay_minutes": 90},
                    ],
                }
            ],
            "assumptions": ["默认上午从北京南站出发"],
        }, ensure_ascii=False)

    svc = ItineraryServices(
        load_state=None,
        load_profile=lambda uid: {"city": "北京"},
        load_history=lambda cid: [{"role": "user", "content": "我要去南京一日游"}],
        generate_candidate=fake_generate,
        carbon_block=lambda *a, **kw: "",
        response_factory=lambda **kw: kw,
        logger=logging.getLogger("test.expert1226"),
    )
    req = SimpleNamespace(city="南京")
    handler = ItineraryHandler(svc, req)
    inv = DomainInvocation(
        user_id="u_exp1226",
        conversation_id="c_exp1226",
        message="北京南站",
    )
    work = ItineraryWork(
        invocation=inv,
        request=req,
        task={"goal": "我要去南京一日游", "version": 3},
        model={"base_city": "南京", "duration_days": 1, "day_stops": {}},
        confirmed="目的地：南京；天数：1天；出发日期：明天；出发地：北京南站",
        instruction="仅输出 schema_version=1 JSON",
    )
    out = handler.propose(work)
    assert len(prompts_seen) == 2
    assert "南京" in prompts_seen[0] and "北京南站" in prompts_seen[0]
    assert "proposal" in out.model
    assert out.model["proposal"]["days"][0]["city"] == "南京"
    assert [s["name"] for s in out.model["proposal"]["days"][0]["stops"]] == ["南京博物院", "夫子庙"]
    assert "南京博物院" in out.text


def test_travel_preference_ranker_skill_preserves_cycling_exclusion():
    """P1: TravelPreferenceRankerSkill must pass excluded_modes to _render_routes/_route_advice and update chips."""
    from agent.travel.skills.catalog import TravelPreferenceRankerSkill
    from agent.travel.skills.base import TravelHarnessContext

    data = {
        "request_kind": "route",
        "origin": "北京南站",
        "destination": "故宫",
        "routes": [
            {"type": "骑行", "mode": "cycling", "duration_min": 35, "distance_km": 9.0, "cost_yuan": 2, "carbon_kg": 0.0},
            {"type": "公交+地铁", "mode": "transit", "line": "14号线", "duration_min": 55, "distance_km": 10.5, "cost_yuan": 4, "carbon_kg": 0.36},
            {"type": "自驾", "mode": "driving", "line": "二环路", "duration_min": 25, "distance_km": 8.5, "cost_yuan": None, "carbon_kg": 1.92},
        ],
        "recommended": {"type": "骑行", "mode": "cycling", "duration_min": 35, "distance_km": 9.0, "cost_yuan": 2, "carbon_kg": 0.0},
        "weather": {"description": "晴", "temp_c": 10, "cycling_ok": True},
    }
    resp = SimpleNamespace(message="initial", suggestions=["a", "b", "今天不想骑行"], tool_result=data, personalization_info={})
    proj = SimpleNamespace(
        stored_event_count=1,
        excluded_targets={"cycling"},
        active_exclusions={"cycling": SimpleNamespace(strength="hard", scope="session")},
        active_facts={},
        active_preferences={},
        effective_weights={},
        effective_priority="balanced",
        expired_or_lifted_constraints=[],
        preferred_targets=set(),
        priority_override=None,
    )
    ctx = TravelHarnessContext(
        user_id="u_exp1226",
        message="明天上午从北京南站去故宫，今天不想骑行",
        conversation_id="c_exp1226",
        belief_projection=proj,
        response=resp,
        tool_result=data,
    )
    TravelPreferenceRankerSkill().run(ctx)
    assert "已按你的要求排除：骑行" in resp.message
    assert "**骑行**" not in resp.message
    assert "今天不想骑行" not in resp.suggestions
    assert "改按低排放优先" in resp.suggestions


def test_confirmed_route_message_no_double_prefix():
    """P2: Missing cost_yuan / carbon_kg must not render '费用 费用未知' or '碳排 碳排暂不可核验'."""
    from agent.travel.route_handler import render_confirmed_route_message

    msg = render_confirmed_route_message(
        {"origin": "北京南站", "destination": "故宫", "weather": {"description": "晴", "temp_c": -5}},
        {"type": "自驾", "distance_km": 8.1, "duration_min": 23, "cost_yuan": None, "carbon_kg": None},
    )
    assert "费用 费用未知" not in msg
    assert "碳排 碳排暂不可核验" not in msg
    assert "费用未知" in msg
    assert "碳排暂不可核验" in msg


def test_pure_recall_matches_gangcai_and_core_has_module_re():
    """P1: '我刚才说的我家几口人，月电费多少？' matches personal_history_only and core.py imports re at module level."""
    from agent import turn_memory
    import agent.core as core_mod

    assert turn_memory.personal_history_only("我刚才说的我家几口人，月电费多少？") is True
    assert turn_memory.personal_history_only("我刚刚提过我住哪？") is True
    assert turn_memory.personal_history_only("帮我规划北京低碳出行") is False
    assert hasattr(core_mod, "re")


def test_energy_html_report_formats_timestamp_priority_and_default_tab():
    """P2: Energy HTML report formats ISO UTC to Beijing time, localizes priority, and defaults active tab to user priority."""
    from agent.html_reporter import HTMLReporter

    profile = {
        "city": "北京",
        "family_size": 3,
        "monthly_electricity_bill": 260,
        "appliances": ["空调", "冰箱", "洗衣机"],
        "priority": "money",
    }
    plan = {
        "id": "plan-exp1226",
        "created_at": "2026-12-25T13:23:39.615305Z",
        "profile_snapshot": dict(profile),
        "actions": [
            {
                "id": "ac_temp_up_1c",
                "title": "空调温度调高 1 度",
                "category": "electricity",
                "difficulty": 1,
                "description": "夏季制冷提高1度",
                "source_ref": "国网参考",
                "estimated_saving_cny_year": 40.0,
                "estimated_saving_kg_co2_year": 37.0,
            }
        ],
    }
    html = HTMLReporter().render_energy_plan(
        user_id="u_exp1226",
        profile=profile,
        profile_sources={"city": "用户确认", "priority": "用户确认"},
        plan=plan,
        today_card={"actions": plan["actions"]},
    )
    assert "2026-12-25 21:23" in html
    assert "2026-12-25T13:23:39.615305Z" not in html
    assert "省钱优先" in html
    assert 'id="tab-money"' in html
    assert 'data-variant-tab="money" role="tab"\n              aria-controls="variant-money" aria-selected="true"' in html
    assert '"default_variant": "money"' in html
