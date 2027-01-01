"""Regression tests for AI Startup Sprint 3 (2026-12-26) arrival card advisory, recovery button dedup, WCAG a11y, and hover/selected distinction."""
from __future__ import annotations

from pathlib import Path


def test_sprint3_frontend_contracts_and_a11y():
    travel_map = Path(r"d:\green-agent\web\travel-map.js").read_text(encoding="utf-8")
    assert "1 日跨城提示" in travel_map
    assert "rec.duration_min >= 360" in travel_map

    index_html = Path(r"d:\green-agent\web\index.html").read_text(encoding="utf-8")
    assert "if (!(turnCommand && chatPostAttempted) && (!error.chatSubmitted || error.chatJobId))" in index_html
    assert 'class="travel-nav-btn" role="button" tabindex="0"' in index_html

    showcase = Path(r"d:\green-agent\web\theory-showcase.js").read_text(encoding="utf-8")
    assert "setAttribute('aria-pressed', isAct ? 'true' : 'false')" in showcase

    cp_css = Path(r"d:\green-agent\web\company-panel.css").read_text(encoding="utf-8")
    assert ".company-panel button:focus-visible" in cp_css

    travel_tpl = Path(r"d:\green-agent\src\agent\templates\travel_plan_report.html").read_text(encoding="utf-8")
    assert "button:hover:not(.active):not([aria-pressed=true]):not(.primary)" in travel_tpl
