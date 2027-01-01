"""Regression tests for Wave 9 Shared Fact-FAQ Cache (D6=A) & AMap Pre-Warm (2026-12-27)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave9_shared_faq_cache_and_amap_prewarm_wired():
    core_src = (ROOT / "src/agent/core.py").read_text(encoding="utf-8")
    assert "GREEN_AGENT_SHARED_FAQ_CACHE" in core_src
    assert "__shared_faq_v1__" in core_src

    tm_js = (ROOT / "web/travel-map.js").read_text(encoding="utf-8")
    assert "global.prewarmTravelMap" in tm_js

    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert "window.prewarmTravelMap()" in html
