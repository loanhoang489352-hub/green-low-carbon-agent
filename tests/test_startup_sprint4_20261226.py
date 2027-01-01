"""Regression tests for AI Startup Sprint 4 (2026-12-26) memory milestone wording/dedup, parallel energy context, daily action localization, and mobile memory button."""
from __future__ import annotations

from pathlib import Path


def test_codex_memory_no_driving_low_carbon_oxymoron():
    """S4-1: Driving confirmation milestone must say '已确认自驾出行方案', not '已确认自驾低碳出行方案'."""
    from memory.codex_memory import _public_milestone_descriptor

    label_drive, _ = _public_milestone_descriptor("travel", {"confirmed_route": "自驾"})
    assert label_drive == "已确认自驾出行方案"
    assert "自驾低碳" not in label_drive

    label_transit, _ = _public_milestone_descriptor("travel", {"confirmed_route": "公交+地铁"})
    assert label_transit == "已确认公交+地铁低碳出行方案"


def test_sprint4_energy_parallel_and_frontend_fixes():
    """S4-2/S4-3/S4-4: Parallel EnergyHandler context, localized daily action difficulty, memory dedup, mobile chat-tools wrap."""
    eh = Path(r"d:\green-agent\src\agent\energy\handler.py").read_text(encoding="utf-8")
    assert "ThreadPoolExecutor(max_workers=2)" in eh

    core_src = Path(r"d:\green-agent\src\agent\core.py").read_text(encoding="utf-8")
    assert '{"easy": "容易", "medium": "适中", "hard": "进阶"}' in core_src

    mem_js = Path(r"d:\green-agent\web\memory-continuity.js").read_text(encoding="utf-8")
    assert "item._dupCount > 1" in mem_js

    css = Path(r"d:\green-agent\web\codex-ui.css").read_text(encoding="utf-8")
    assert "flex-wrap: wrap;" in css
