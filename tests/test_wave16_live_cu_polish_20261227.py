"""Wave 16 tests: Live Computer-Use P1/P2 fixes (2026-12-27)."""
from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(os.environ.get("GREEN_AGENT_WEB_DIR") or (ROOT / "web"))


def test_single_turn_eco_intent_overrides_standing_comfort_weights():
    src = (ROOT / "src" / "agent" / "travel" / "route_handler.py").read_text(encoding="utf-8")
    assert "最环保|最低碳|最省碳|碳排最低|最绿色|低碳优先|减碳优先|环保优先" in src
    assert "travel_weights_from_belief(None, priority=override)" in src


def test_freezing_cycling_guard_suppresses_cycling_copy_and_chip():
    from agent.travel.route_handler import _route_advice

    data = {
        "weather": {"cycling_ok": False, "temp_c": -3.9},
        "recommended": {"type": "自驾"},
        "routes": [{"type": "自驾"}, {"type": "公交+地铁"}],
    }
    tips = _route_advice(data, commute_mode=None, excluded_modes=set())
    joined = " ".join(tips)
    assert "公交或地铁方案" in joined
    assert "或骑行方案" not in joined

    src = (ROOT / "src" / "agent" / "travel" / "route_handler.py").read_text(encoding="utf-8")
    assert "(data.get('weather') or {}).get('cycling_ok') is False" in src


def test_chat_react_emits_knowledge_refs_and_suppresses_fact_scaffold():
    src = (ROOT / "src" / "agent" / "core.py").read_text(encoding="utf-8")
    assert "react_knowledge_refs = []" in src
    assert "knowledge_refs=react_knowledge_refs[:6]" in src
    assert "_is_pure_fact_query = bool(" in src
    assert "if not _is_pure_recall and not _is_pure_fact_query:" in src


def test_frontend_artifact_dedup_and_no_iframe_sandbox_warning():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "codex-ui.css").read_text(encoding="utf-8")
    assert 'id="ga-ap-iframe" class="ga-ap-iframe" hidden title="交互式完整报告预览"></iframe>' in html
    assert "allow-same-origin" not in html.split('id="ga-ap-iframe"')[1][:180]
    assert "ga-canvas-linked-pill" in html
    assert "is-in-artifact-pane" in html
    assert ".ga-canvas-linked-pill" in css
    assert ".message.is-in-artifact-pane .msg-slot-primary > .energy-card" in css
