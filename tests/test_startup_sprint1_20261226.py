"""Regression tests for AI Startup Sprint 1 (2026-12-26) P0/P1/P2 optimizations."""
from __future__ import annotations

from pathlib import Path


def test_energy_barrier_pivot_routes_to_energy_planning():
    """P0-1: Energy barrier resistance ('今天太热了，空调不想调高1度，换个更舒服的省电办法') routes to energy_planning."""
    from agent.routing.router import Router
    from agent.intent import IntentRecognizer

    router = Router(IntentRecognizer(), model=lambda *a, **kw: None)
    state = {"active_domain": "energy", "recent": [{"role": "assistant", "content": "家庭节能方案已确认"}]}
    demand = router.understand("今天太热了，空调不想调高1度，换个更舒服的省电办法", state=state, profile={})
    assert demand.domain == "energy"
    assert demand.intent == "energy_planning"
    assert demand.rule == "energy_barrier_pivot"
    assert not getattr(demand, "daily_action", False)


def test_ac_temp_up_1c_arithmetic_matches_user_setting():
    """P1-3: User with ac_temp_setting=24 gets '今天晚上(调到 25°C)' (not hardcoded 26°C)."""
    from agent.energy.models import HouseholdProfile
    from agent.energy.planner import EnergyPlanner

    profile = HouseholdProfile(
        user_id="u_sprint1",
        city="北京",
        family_size=3,
        monthly_electricity_bill=260.0,
        appliances=["空调", "冰箱", "洗衣机"],
        ac_temp_setting=24.0,
        priority="money",
    )
    plan = EnergyPlanner().generate_plan(profile)
    ac_actions = [a for a in plan.actions if a.id == "ac_temp_up_1c"]
    assert ac_actions, "Expected ac_temp_up_1c in plan"
    assert "25°C" in ac_actions[0].when_to_do
    assert "26°C" not in ac_actions[0].when_to_do


def test_profile_icon_and_frontend_localization_and_a11y():
    """P1-1 & P1-2: No literal [TIP], localized profile/memory labels, a11y labels, wiki sync=600s, low-risk reflect gate."""
    from user_profile.user_profile import UserProfileManager

    energy_interest = next(i for i in UserProfileManager.ECO_INTERESTS if i["id"] == "energy_saving")
    assert energy_interest["icon"] == "💡"
    assert "[TIP]" not in str(UserProfileManager.ECO_INTERESTS)

    sched_src = Path(r"d:\green-agent\src\scheduler.py").read_text(encoding="utf-8")
    assert 'sync_configured_wiki, "interval", seconds=600' in sched_src

    disp_src = Path(r"d:\green-agent\src\agent\tool_dispatcher.py").read_text(encoding="utf-8")
    assert "skipped_low_risk" in disp_src

    index_html = Path(r"d:\green-agent\web\index.html").read_text(encoding="utf-8")
    assert 'for="login-username"' in index_html
    assert 'for="api-key-input"' in index_html
    assert 'aria-label="按来源筛选技能"' in index_html
    assert "peak_offpeak_usage: '峰谷用电习惯'" in index_html
    assert "mixed: '峰谷混用'" in index_html
    assert "beijing: '北京'" in index_html

    mem_js = Path(r"d:\green-agent\web\memory-continuity.js").read_text(encoding="utf-8")
    assert "cycling: '骑行'" in mem_js

    css = Path(r"d:\green-agent\web\codex-ui.css").read_text(encoding="utf-8")
    assert "body .welcome-pet { display: none !important; }" in css
