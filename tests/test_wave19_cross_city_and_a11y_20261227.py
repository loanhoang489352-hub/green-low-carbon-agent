"""Wave 19 tests: Cross-city step collapse, 1-2 day timeliness hint, DAG a11y, and error punctuation."""
from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(os.environ.get("GREEN_AGENT_WEB_DIR") or (ROOT / "web"))


def test_cross_city_arrival_collapses_long_steps_and_hints_short_trips():
    js = (WEB_DIR / "travel-map.js").read_text(encoding="utf-8")
    assert "itinerary-arrival-steps" in js
    assert "展开逐段走法（共 " in js
    assert "itinerary-arrival-hint" in js
    assert "days.length <= 2" in js


def test_skill_dag_svg_uses_group_role_for_accessible_nodes():
    js = (WEB_DIR / "skills.js").read_text(encoding="utf-8")
    assert 'class="pack-dag-svg"' in js
    assert 'role="group" aria-label="多技能编排流程图"' in js
    assert 'role="img" aria-label="多技能编排流程图"' not in js


def test_error_message_strips_duplicate_trailing_period():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert ".replace(/[。！!]+$/, '')}。可先查看本轮结果或历史记录。" in html
