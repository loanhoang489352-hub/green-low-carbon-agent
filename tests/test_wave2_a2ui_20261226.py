"""Regression tests for Wave 2 Non-Text-LLM A2UI & 1-Shot Canvases (2026-12-26)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave2_served_report_csp_allows_same_origin():
    src = (ROOT / "src/server/routers/reports.py").read_text(encoding="utf-8")
    assert "connect-src 'self'" in src
    assert "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self';" in src


def test_wave2_memory_continuity_eliminates_window_prompt():
    js = (ROOT / "web/memory-continuity.js").read_text(encoding="utf-8")
    assert "window.prompt" not in js
    assert "ga-mem-inline-edit" in js
    assert "ga-mem-edit-input" in js


def test_wave2_energy_card_inline_micro_form_and_variant_switch():
    js = (ROOT / "web/energy-card.js").read_text(encoding="utf-8")
    assert "energy-micro-form" in js
    assert "energy-switch-priority-btn" in js
    assert "energy_precision_update" in js
    assert "energy_priority_switch" in js


def test_wave2_card_first_optimistic_skeleton_and_travel_quick_intake():
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert "ga-card-first" in html
    assert "ga-stream-skeleton" in html
    assert "ga-travel-quick-intake" in html

    stream_js = (ROOT / "web/codex-stream.js").read_text(encoding="utf-8")
    assert ".ga-stream-skeleton" in stream_js

    css = (ROOT / "web/codex-ui.css").read_text(encoding="utf-8")
    assert "@keyframes ga-skel-shimmer" in css
    assert "#memory-open-btn:not([hidden])" in css
