"""Regression tests for Wave 14 Perplexity Citations [1], Co-Planning Chips & Green-AI Eco Badge."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave14_frontier_ux_pack_wired():
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert "window.FrontierUX" in html
    assert "mountInlineCitations" in html
    assert "mountCoPlanningChips" in html
    assert "mountEcoComputeBadge" in html
    assert "严寒禁骑守卫已生效" in html
    assert "🌱 绿色省算" in html
    assert "运行中可预输补充约束" in html

    css = (ROOT / "web/codex-ui.css").read_text(encoding="utf-8")
    assert ".ga-cite-popover" in css
    assert ".ga-coplan-bar" in css
    assert ".ga-eco-ai-badge" in css
