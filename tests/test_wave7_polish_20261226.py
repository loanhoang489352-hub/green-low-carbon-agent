"""Regression tests for Wave 7 Dual-Domain Report Closure, Evidence Localization & Energy Speedup."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave7_core_evidence_status_localized_to_chinese():
    src = (ROOT / "src/agent/core.py").read_text(encoding="utf-8")
    assert '"verified_current": "现行有效"' in src
    assert "证据级别:{grade_cn}" in src
    assert "(证据:{grade_cn}," in src


def test_wave7_travel_report_same_origin_barrier_sync_and_sandbox_audit():
    tpl = (ROOT / "src/agent/templates/travel_plan_report.html").read_text(encoding="utf-8")
    assert "fetch('/api/behavior/barrier-rescue'" in tpl
    assert "behavior_key:'low_carbon_travel'" in tpl
    from agent.sandbox_runtime import audit_html_artifact
    audit = audit_html_artifact(tpl)
    assert audit.passed is True, audit.violations


def test_wave7_energy_reasoner_max_tokens_bounded():
    src = (ROOT / "src/agent/energy/handler.py").read_text(encoding="utf-8")
    assert "call_options['max_tokens'] = 480" in src
