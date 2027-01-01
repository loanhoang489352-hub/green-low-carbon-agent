"""Wave 17 tests: Freezing cycling weather flag sync & native Travel AMap reparenting."""
from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(os.environ.get("GREEN_AGENT_WEB_DIR") or (ROOT / "web"))


def test_render_routes_excludes_cycling_in_freezing_weather():
    from agent.travel.route_handler import _render_routes

    data = {
        "weather": {"description": "晴", "temp_c": -3.9, "cycling_ok": None},
        "recommended": {"type": "公交+地铁", "duration_min": 40, "cost_yuan": 4.0, "carbon_kg": 0.31},
        "routes": [
            {"type": "公交+地铁", "line": "地铁9号线", "distance_km": 11.2, "duration_min": 40, "cost_yuan": 4.0, "carbon_kg": 0.31},
            {"type": "骑行", "distance_km": 10.4, "duration_min": 41, "cost_yuan": 0.0, "carbon_kg": 0.0},
            {"type": "自驾", "distance_km": 11.8, "duration_min": 22, "cost_yuan": 18.0, "carbon_kg": 2.14},
        ],
    }
    md = _render_routes(data, "北京西站", "天安门")
    assert "公交+地铁" in md
    assert "**骑行**" not in md
    assert "⚠️ 不建议" in md


def test_route_handler_syncs_cycling_ok_false_and_replaces_chip():
    src = (ROOT / "src" / "agent" / "travel" / "route_handler.py").read_text(encoding="utf-8")
    assert "data['weather']['cycling_ok'] = False" in src
    assert "仅看地铁直达" in src
    cat = (ROOT / "src" / "agent" / "travel" / "skills" / "catalog.py").read_text(encoding="utf-8")
    assert "evaluate_cycling_weather(data[\"weather\"])" in cat
    assert "仅看地铁直达" in cat


def test_artifact_canvas_reparents_live_travel_card_and_restores_on_close():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "codex-ui.css").read_text(encoding="utf-8")
    assert "function restoreMovedCard()" in html
    assert "ga-travel-card-anchor" in html
    assert "mp._amapMap.resize()" in html
    assert "clone.querySelectorAll('.travel-map-placeholder')" not in html
    assert ".ga-ap-body .travel-map-placeholder" in css
    # Ensure clearLinkedMsg does NOT undo renderSummary's card move during open()
    clm = html.split("function clearLinkedMsg()")[1].split("function linkActiveMsg")[0]
    assert "restoreMovedCard()" not in clm
    cls_fn = html.split("function close()")[1].split("function toggle()")[0]
    assert "restoreMovedCard()" in cls_fn
    # Ensure delegated click/keydown listeners bind to #ga-ap-body as well as #chat-container
    del_fn = html.split("function setupChatContainerDelegation()")[1].split("document.addEventListener('DOMContentLoaded', setupChatContainerDelegation)")[0]
    assert "document.getElementById('ga-ap-body')" in del_fn
    assert "handleDelegatedClick" in del_fn
