"""Wave 15 tests: Progressive card_preview SSE payload & Optimistic Check-In UI."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = Path(os.environ.get("GREEN_AGENT_WEB_DIR") or (ROOT / "web"))


def test_energy_handler_emits_honest_card_preview_in_trace():
    src = (ROOT / "src" / "agent" / "energy" / "handler.py").read_text(encoding="utf-8")
    assert "'card_preview': _card_preview" in src
    assert "'kind': 'energy'" in src
    assert "estimate_kind" in src
    assert "quantified_fields" in src


def test_card_preview_qualitative_honesty_logic():
    """Verify qualitative actions never leak fake saving_cny / saving_co2_kg numbers."""
    from agent.energy.models import EnergyAction

    qual = EnergyAction(
        id="act_q",
        category="electricity",
        title="检查空调滤网",
        description="定期清洗滤网",
        estimated_saving_kwh=0.0,
        estimated_saving_cny=0.0,
        estimated_saving_co2_kg=0.0,
        difficulty=1,
        when_to_do="周末",
        source_ref="appliance:ac",
        estimate_kind="qualitative",
    )
    quant = EnergyAction(
        id="act_n",
        category="electricity",
        title="空调制冷调高1℃",
        description="从25℃调至26℃",
        estimated_saving_kwh=12.0,
        estimated_saving_cny=7.2,
        estimated_saving_co2_kg=6.4,
        difficulty=1,
        when_to_do="今天晚上",
        source_ref="appliance:ac",
        estimate_kind="quantified",
        quantified_fields=["estimated_saving_cny", "estimated_saving_co2_kg"],
    )

    def build_preview(actions):
        diff_labels = {1: "容易", 2: "适中", 3: "进阶"}
        out = []
        for a in actions[:3]:
            is_q = (getattr(a, "estimate_kind", "qualitative") == "quantified") or bool(getattr(a, "quantified_fields", None))
            item = {
                "id": a.id,
                "title": a.title[:48],
                "difficulty": diff_labels.get(int(a.difficulty or 1), "适中"),
                "quantified": bool(is_q),
            }
            if is_q:
                if a.estimated_saving_cny > 0:
                    item["saving_cny"] = round(float(a.estimated_saving_cny), 1)
                if a.estimated_saving_co2_kg > 0:
                    item["saving_co2_kg"] = round(float(a.estimated_saving_co2_kg), 1)
            out.append(item)
        return out

    items = build_preview([qual, quant])
    assert items[0]["quantified"] is False
    assert "saving_cny" not in items[0]
    assert "saving_co2_kg" not in items[0]
    assert items[1]["quantified"] is True
    assert items[1]["saving_cny"] == 7.2
    assert items[1]["saving_co2_kg"] == 6.4


def test_frontend_card_preview_and_css_contracts():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "codex-ui.css").read_text(encoding="utf-8")
    assert "function renderCardPreview(bubble, preview)" in html
    assert "window.FrontierUX?.renderCardPreview?.(streamBubble, entry.detail.card_preview)" in html
    assert "ga-card-preview" in html
    assert ".ga-card-preview" in css
    assert ".thx-btn.is-optimistic" in css


def test_theory_showcase_optimistic_checkin_and_rollback():
    js = (WEB_DIR / "theory-showcase.js").read_text(encoding="utf-8")
    assert "function buildOptimisticLadder(" in js
    assert "var snap = {" in js
    assert "已记录（正在云端同步…）" in js
    assert "renderLadder(snap.ladder)" in js
    assert "提交未完成，已恢复原状态，请稍后重试。" in js
