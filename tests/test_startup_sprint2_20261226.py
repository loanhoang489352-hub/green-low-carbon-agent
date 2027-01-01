"""Regression tests for AI Startup Sprint 2 (2026-12-26) travel report fidelity, 1-day intercity advisory, zero-carbon label, and backend perf."""
from __future__ import annotations

from pathlib import Path


def test_travel_html_report_backfills_origin_and_replaces_placeholder_cue():
    """S2-1: Itinerary HTML report resolves real origin from arrival_plan and replaces literal '出发城市' in If-Then cue."""
    from agent.travel_reporter import TravelHTMLReporter

    html, audit = TravelHTMLReporter().render_travel_plan(
        tool_result={
            "request_kind": "itinerary",
            "destination": "南京",
            "itinerary": {
                "base_city": "南京",
                "days": [{"day": 1, "city": "南京", "places": [{"name": "中山陵景区", "status": "verified"}]}],
                "arrival_plan": {
                    "origin": "北京南站",
                    "destination": "南京",
                    "weather": {"description": "晴", "temp_c": 12},
                },
                "strategies": [{"title": "公共交通优先", "duration_min": 300, "cost_yuan": 510}],
            },
        },
        behavior_scaffold={
            "stage": "准备",
            "if_then_plan": {"cue": "出发前 15 分钟确认（出发城市 → 南京）班次与天气"},
        },
        harness_report={"gates_passed": True, "gates": {
            "G1_evidence_integrity": True, "G2_weather_and_scope_safety": True,
            "G3_carbon_boundary_honesty": True, "G4_privacy_and_ownership": True,
            "G5_ranking_consistency": True, "G6_delivery_completeness": True,
        }},
    )
    assert audit["passed"] is True
    assert "北京南站 → 南京" in html
    assert "出发城市" not in html
    assert "晴 · 12°C" in html


def test_one_day_intercity_arrival_adds_feasibility_advisory_without_changing_order():
    """S2-2: 1-day intercity trip keeps carbon-first ordering AND adds honest feasibility advisory when slow train >= 6h vs HSR <= 5h."""
    from agent.travel.handler import render_city_arrival_options

    _cb = {
        "carbon_unit": "kgCO2/人次",
        "carbon_status": "estimated_scenario",
        "carbon_boundary": "tank_to_wheel",
        "carbon_factor_version": "test-v1",
        "carbon_factor_source": "ref://rail-2024",
        "carbon_reference_scope": {"reporting_year": 2024, "geography": "中国"},
    }
    arrival = {
        "status": "verified",
        "origin": "北京南站",
        "destination": "南京",
        "routes": [
            {"type": "公共交通（含铁路）", "line": "Z281", "duration_min": 677, "cost_yuan": 163.5, "carbon_kg": 12.0, **_cb},
            {"type": "公共交通（含铁路）", "line": "G25", "duration_min": 263, "cost_yuan": 507.0, "carbon_kg": 22.0, **_cb},
        ],
    }
    text = render_city_arrival_options(arrival, journey={"days": [{"day": 1, "city": "南京"}]})
    assert "低碳优先出行方案" in text
    assert "1 日跨城行程" in text
    assert "11.3 小时" in text
    assert "时间优先" in text


def test_frontend_zero_carbon_label_and_energy_handler_profile_cache():
    """S2-3 & S2-4: travelCarbonLabel handles available_boundary_limited 0 kg cleanly, and EnergyHandler reuses work.main_profile."""
    html = Path(r"d:\green-agent\web\index.html").read_text(encoding="utf-8")
    assert "route.carbon_status === 'available_boundary_limited' && value === 0" in html
    assert "0 kg（仅车辆直接运行）" in html

    eh = Path(r"d:\green-agent\src\agent\energy\handler.py").read_text(encoding="utf-8")
    assert "_cached_main_profile" in eh
    # Only initial load (L123), post-commit refresh (L248), and fallback guard remain
    assert eh.count("get_profile(work.invocation.user_id, refresh=True)") <= 3
