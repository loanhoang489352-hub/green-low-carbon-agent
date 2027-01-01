"""Wave 20 tests: Profile/Graph/Memory localization, deduplication, and Policy UX upgrades."""
from __future__ import annotations

import os
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(os.environ.get("GREEN_AGENT_WEB_DIR") or (ROOT / "web"))


def test_beta_features_policy_search_pagination_ask_and_profile_dedup():
    js = (WEB_DIR / "beta-features.js").read_text(encoding="utf-8")
    assert "water_conservation:'家庭节水'" in js
    assert "carbon_offset:'碳抵消与碳普惠'" in js
    assert "h3.textContent.includes('家庭节能画像')" in js
    assert 'id="policy-search-input"' in js
    assert "policy-summary-clamp" in js
    assert "▶ 问智能体解读" in js
    assert "加载更多动态（还剩" in js
    assert "同步于：" not in js


def test_profile_graph_full_localization_and_semantic_dedup():
    js = (WEB_DIR / "profile-graph.js").read_text(encoding="utf-8")
    assert "ac_temp_setting:'空调温度设定'" in js
    assert "home_size_sqm:'住房面积(㎡)'" in js
    assert "beijing:'北京'" in js
    assert "money:'省钱优先'" in js
    assert "commute_mode:'通勤方式'" in js
    assert "relations[String(r || '').trim().toLowerCase()]" in js
    assert "seenSemantic" in js


def test_memory_hub_belief_localization_and_timeline_relation_dedup():
    js = (WEB_DIR / "memory-continuity.js").read_text(encoding="utf-8")
    assert "ac_clean_filter: '清洗空调滤网'" in js
    assert "travel_mode_choice: '出行方式偏好'" in js
    assert "seenTl" in js
    assert "seenRel" in js


def test_profile_top_actions_and_policy_styles():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "codex-ui.css").read_text(encoding="utf-8")
    assert 'class="profile-top-actions"' in html
    assert ".profile-top-actions" in css
    assert ".policy-ask-btn" in css
    assert ".policy-summary-clamp" in css
