"""Wave 18 tests: travel_place_batch HTTP 200 validation, cross-view canvas isolation, and Skill Market UI."""
from __future__ import annotations

import os
from pathlib import Path
import pytest


ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(os.environ.get("GREEN_AGENT_WEB_DIR") or (ROOT / "web"))


def test_plan_action_kwargs_accepts_valid_travel_place_batch():
    from server.routers.chat import plan_action_kwargs

    payload = {
        "conversation_id": "conv-123",
        "plan_action": {
            "type": "travel_place_batch",
            "task_id": "task-abc",
            "task_version": 3,
            "choices": [
                {"day": 1, "place_index": 1, "poi_id": "B00190B8ZD"},
                {"day": 1, "place_index": 2, "poi_id": "B00190C123"},
            ],
        },
    }
    res = plan_action_kwargs(payload)
    assert res["plan_action"]["type"] == "travel_place_batch"
    assert len(res["plan_action"]["choices"]) == 2


def test_plan_action_kwargs_rejects_malformed_travel_place_batch():
    from server.routers.chat import plan_action_kwargs
    from server.errors import APIError

    with pytest.raises(APIError):
        plan_action_kwargs({
            "conversation_id": "conv-123",
            "plan_action": {
                "type": "travel_place_batch",
                "task_id": "task-abc",
                "task_version": 3,
                "choices": [],
            },
        })


def test_cross_view_artifact_canvas_isolation_and_skill_pack_launch():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "window.ArtifactCanvas?.setTabVisible?.(this.dataset.tab === 'chat');" in html
    assert "function setTabVisible(isChatTab)" in html
    assert "window.launchSkillPack = function (promptText)" in html
    assert 'id="skill-dev-toggle"' in html
    assert 'id="skill-doctor" hidden' in html
    assert "CURATED CAPABILITIES" not in html


def test_skill_market_localization_interactive_dag_and_dedup():
    js = (WEB_DIR / "skills.js").read_text(encoding="utf-8")
    css = (WEB_DIR / "codex-ui.css").read_text(encoding="utf-8")
    assert "lifestyle: '绿色生活'" in js
    assert "profile: '用户画像'" in js
    assert "reasoning: '智能推理'" in js
    assert "INTERNAL_DEV_SKILLS" in js
    assert "data-action=\"try-pack\"" in js
    assert "▶ 立即在对话中试用" in js
    assert "pack-modal-x" in js
    assert "pack-node-inspector" in js
    assert "data-dag-node-id" in js
    assert "state.loading && state.lastLoadKey === loadKey" in js
    assert ".pack-try-btn" in css
    assert ".pack-node-inspector" in css
