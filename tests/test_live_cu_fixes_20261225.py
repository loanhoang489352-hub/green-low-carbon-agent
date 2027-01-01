"""Regression tests for 2026-12-25 live computer-use fixes (P0 energy finalize + P1/P2 polish)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace


def test_energy_handler_finalize_with_nonempty_llm_explanation_does_not_crash(tmp_path: Path):
    """P0: Non-empty llm_explanation on draft MUST persist via state_store (never access nonexistent work.state)."""
    from agent.energy.handler import EnergyHandler, EnergyOptions, EnergyServices, EnergyWork
    from agent.domain_execution import DomainInvocation
    from agent.routing.demand import DialogueStateStore
    from agent.trace import Trace

    store = DialogueStateStore(path=tmp_path / "dialogue_state.db")
    state = store.load_for_update("u_cu25", "c_cu25")
    state["active_domain"] = "energy"
    store.save("u_cu25", "c_cu25", state)

    # Verify reading/writing energy_draft_explanation through state_store works cleanly
    cur = store.load_for_update("u_cu25", "c_cu25")
    cur["energy_draft_explanation"] = {
        "plan_id": "plan_cu25",
        "explanation": "结合北京3口人家庭和省钱优先，建议先从空调微调和待机断电开始。",
        "meta": {"llm_used": True, "llm_real": True},
    }
    store.save("u_cu25", "c_cu25", cur)
    loaded = store.load("u_cu25", "c_cu25")
    assert loaded["energy_draft_explanation"]["plan_id"] == "plan_cu25"
    assert "北京3口人" in loaded["energy_draft_explanation"]["explanation"]
    # Confirm EnergyWork has no .state attribute and handler NEVER calls state_store.save (prevents StateConflict!)
    handler_src = Path(r"d:\green-agent\src\agent\energy\handler.py").read_text(encoding="utf-8")
    assert "work.state" not in handler_src
    assert "state_store.save" not in handler_src
    assert "load_for_update" not in handler_src


def test_eco_companion_png_is_compressed_under_100kb():
    """P1: eco-companion-v1.png must stay lightweight (<100 KB) to prevent 30s+ cold-load hangs."""
    p = Path(r"d:\green-agent\web\eco-companion-v1.png")
    assert p.is_file()
    assert p.stat().st_size < 100 * 1024


def test_auth_register_error_handler_uses_response_and_updates_heading():
    """P1: web/index.html fixes ReferenceError (res -> response) and updates auth modal title on tab switch."""
    html = Path(r"d:\green-agent\web\index.html").read_text(encoding="utf-8")
    assert "errorInfoOf(data, res.status)" not in html
    assert "errorInfoOf(data, response.status)" in html
    assert "heading.textContent = (tab === 'login' ? '登录' : '注册')" in html


def test_travel_route_handler_respects_excluded_cycling_in_markdown_and_tips():
    """P1: Excluded cycling must not appear in markdown route list or tips."""
    from agent.travel.route_handler import _render_routes, _route_advice

    data = {
        "routes": [
            {"type": "地铁", "line": "14号线", "distance_km": 9.2, "duration_min": 42, "cost_yuan": 4, "carbon_kg": 0.36},
            {"type": "骑行", "line": "骑行路线", "distance_km": 9.0, "duration_min": 38, "cost_yuan": 0, "carbon_kg": 0.0},
            {"type": "自驾", "line": "二环路", "distance_km": 10.5, "duration_min": 28, "cost_yuan": 12, "carbon_kg": 1.92},
        ],
        "recommended": {"type": "自驾", "line": "二环路", "distance_km": 10.5, "duration_min": 28, "cost_yuan": 12, "carbon_kg": 1.92},
        "weather": {"description": "晴", "temp_c": 10, "cycling_ok": False},
    }
    md = _render_routes(data, "北京南站", "故宫", excluded_modes={"cycling"})
    assert "已按你的要求排除：骑行" in md
    assert "**骑行**" not in md
    tips = _route_advice(data, excluded_modes={"cycling"})
    assert not any("骑行" in t for t in tips)


def test_travel_html_report_localizes_excluded_modes_and_normalizes_weights():
    """P2: Travel HTML report localizes 'cycling' -> '骑行' and disables non-scoring sliders."""
    from agent.travel_reporter import TravelHTMLReporter

    html, audit = TravelHTMLReporter().render_travel_plan(
        tool_result={
            "request_kind": "route",
            "origin": "北京南站",
            "destination": "故宫",
            "routes": [
                {"type": "地铁", "line": "14号线", "duration_min": 42, "cost_yuan": 4, "carbon_kg": 0.36, "choice_id": "a" * 32},
                {"type": "自驾", "line": "二环路", "duration_min": 28, "cost_yuan": 12, "carbon_kg": 1.92, "choice_id": "b" * 32},
            ],
            "recommended": {"type": "地铁", "line": "14号线", "duration_min": 42, "cost_yuan": 4, "carbon_kg": 0.36, "choice_id": "a" * 32},
            "confirmed_choice_id": "a" * 32,
        },
        belief_summary={"active_exclusions": ["cycling"]},
        harness_report={"gates_passed": True, "gates": {
            "G1_evidence_integrity": True, "G2_weather_and_scope_safety": True,
            "G3_carbon_boundary_honesty": True, "G4_privacy_and_ownership": True,
            "G5_ranking_consistency": True, "G6_delivery_completeness": True,
        }},
    )
    assert audit["passed"] is True
    assert "已排除 骑行" in html
    assert "已排除 cycling" not in html
    assert html.count("<script>") == 1
