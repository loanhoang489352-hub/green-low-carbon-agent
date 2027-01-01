"""Regression tests for Wave 8 Human Factors Declutter & D4/D5 Fast-Path (2026-12-27)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave8_patterns_recognize_appliance_faq_deterministically():
    from agent.routing.patterns import is_green_knowledge_query

    assert is_green_knowledge_query("冰箱冷藏室设几度最省电？") is True
    assert is_green_knowledge_query("空调夏天开几度最省电") is True
    assert is_green_knowledge_query("洗衣机快洗模式省电吗？") is True
    # Planning requests must NOT be hijacked into QA
    assert is_green_knowledge_query("帮我制定一份家庭节能方案") is False


def test_wave8_d5_pure_faq_prunes_wiki_and_memory():
    from agent.loop.deciders import RuleDecider

    faq_plan = RuleDecider.plan("冰箱冷藏室设几度最省电？", domain="general", rag_ready=True, wiki_allowed=True)
    faq_actions = [d.action for d in faq_plan]
    assert "knowledge.search" in faq_actions
    assert "wiki.read" not in faq_actions
    assert "memory.recall" not in faq_actions

    personal_plan = RuleDecider.plan("我家冰箱设几度最省电？", domain="general", rag_ready=True, wiki_allowed=True)
    personal_actions = [d.action for d in personal_plan]
    assert "wiki.read" in personal_actions
    assert "memory.recall" in personal_actions


def test_wave8_human_factors_ui_invariants():
    css = (ROOT / "web/codex-ui.css").read_text(encoding="utf-8")
    assert "--cx-muted: #51665d;" in css
    assert ".message.assistant .answer-body { max-width: 680px; }" in css
    assert "min-height: 44px !important;" in css

    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert "展开详细文字解读" in html
    assert "const minLen = cardFirst ? 220 : 1400;" in html

    ts = (ROOT / "web/theory-showcase.js").read_text(encoding="utf-8")
    assert "compact: true," in ts
    umx = (ROOT / "web/utility-mixer.js").read_text(encoding="utf-8")
    assert "if (opts && opts.compact) list.hidden = true;" in umx
