"""Regression tests for Wave 5 Live Closure & Telemetry Hardening (2026-12-26)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave5_single_verified_carbon_route_beats_unverified_neutral_prior():
    """Even with only 1 verified-carbon route vs 1 carbon_kg=None route, verified route must win."""
    from agent.decision.scorer import score_travel_routes

    routes = [
        {"type": "地铁", "duration_min": 30, "distance_km": 10, "cost_yuan": 4, "carbon_kg": 0.3},
        {"type": "未知方式", "duration_min": 30, "distance_km": 10, "cost_yuan": 4, "carbon_kg": None},
    ]
    ranked, _, _ = score_travel_routes(routes, priority="environment")
    assert ranked[0]["type"] == "地铁"
    assert ranked[0]["personalized_score"] > ranked[1]["personalized_score"]


def test_wave5_live_state_idle_poll_reduced_and_report_bidirectional_sync():
    umx = (ROOT / "web/utility-mixer.js").read_text(encoding="utf-8")
    assert "window.setInterval(refresh, 20000)" in umx

    rep_router = (ROOT / "src/server/routers/reports.py").read_text(encoding="utf-8")
    assert "content.replace(\"connect-src 'none'\", \"connect-src 'self'\", 1)" in rep_router

    tpl = (ROOT / "src/agent/templates/energy_plan_report.html").read_text(encoding="utf-8")
    # Offline template still keeps connect-src 'none' in meta CSP
    assert "connect-src 'none'" in tpl
    assert "syncOnlineBehavior('/api/behavior/quick-checkin'" in tpl
    assert "syncOnlineBehavior('/api/behavior/barrier-rescue'" in tpl
    # Must pass audit_html_artifact (no external absolute fetch)
    from agent.sandbox_runtime import audit_html_artifact
    audit = audit_html_artifact(tpl)
    assert audit.passed is True, audit.violations
