"""Dynamic context budget: dual trigger/target lines, legacy ceilings preserved."""
import pytest

from agent.context_budget import current_plan, plan
from agent.context_pack import build_context_pack, CONTEXT_PACK_MAX_CHARS
from agent.context_compactor import (
    MODERN_HISTORY_BUDGET_TOKENS, estimate_tokens, prepare_history,
)


@pytest.fixture(autouse=True)
def _default_window(monkeypatch):
    for name in ("CONTEXT_MODEL_WINDOW_TOKENS", "CONTEXT_OUTPUT_RESERVE_TOKENS",
                 "CONTEXT_SAFETY_TOKENS", "CONTEXT_NEXT_GROWTH_TOKENS"):
        monkeypatch.delenv(name, raising=False)


def test_default_window_preserves_legacy_ceilings():
    p = current_plan()
    assert p.history_budget_tokens == MODERN_HISTORY_BUDGET_TOKENS == 4800
    assert p.pack_max_chars == CONTEXT_PACK_MAX_CHARS == 16000
    assert p.input_budget_tokens == p.model_window_tokens - p.output_reserve_tokens - p.safety_tokens
    assert p.trigger_tokens >= p.target_tokens > 0


def test_small_window_scales_down_instead_of_overflowing(monkeypatch):
    monkeypatch.setenv("CONTEXT_MODEL_WINDOW_TOKENS", "8192")
    p = plan()
    assert p.input_budget_tokens < 8192
    assert p.history_budget_tokens < MODERN_HISTORY_BUDGET_TOKENS
    assert p.pack_max_chars < CONTEXT_PACK_MAX_CHARS
    assert p.target_tokens < p.trigger_tokens
    assert p.history_budget_tokens >= 768 and p.pack_max_chars >= 768


def test_large_window_never_exceeds_static_caps(monkeypatch):
    monkeypatch.setenv("CONTEXT_MODEL_WINDOW_TOKENS", "128000")
    p = plan()
    assert p.history_budget_tokens == 4800
    assert p.pack_max_chars == 16000


def test_next_growth_pulls_trigger_below_input_budget(monkeypatch):
    monkeypatch.setenv("CONTEXT_MODEL_WINDOW_TOKENS", "32768")
    monkeypatch.setenv("CONTEXT_NEXT_GROWTH_TOKENS", "6000")
    p = plan()
    assert p.trigger_tokens == p.input_budget_tokens - 6000
    assert p.target_tokens == int(p.trigger_tokens * 0.75)
    assert p.should_compress(p.trigger_tokens) is False
    assert p.should_compress(p.trigger_tokens + 1) is True


def test_prepare_history_fits_dynamic_budget(monkeypatch):
    monkeypatch.setenv("CONTEXT_MODEL_WINDOW_TOKENS", "8192")
    budget = current_plan().history_budget_tokens
    msgs = []
    for i in range(8):
        msgs.append({"role": "user", "content": f"第{i}轮问题 " + "空调温度设多少合适" * 80})
        msgs.append({"role": "assistant", "content": f"第{i}轮回答 " + "建议设为二十六度并配合风扇" * 80})
    prepared = prepare_history(msgs, keep_turns=6, budget_tokens=budget, query="空调")
    used = sum(estimate_tokens(m["content"]) for m in prepared)
    assert used <= budget + 8  # per-message formatting allowance
    assert used < 4800


def test_pack_summary_reports_budget_and_integrity():
    pack = build_context_pack(
        user_id="u1", conversation_id="c1",
        task={"user_id": "u1", "conversation_id": "c1", "goal": "本月节电"},
        profile={"fact_evidence": {"family_size": {"value": 3}}},
        budget={"trigger_tokens": 100, "max_chars": 16000},
    )
    s = pack.summary()
    assert s["budget"]["trigger_tokens"] == 100
    assert s["budget"]["max_chars"] == 16000
    assert s["integrity"]["ok"] is True
    assert s["integrity"]["critical_sections"] == ["task"]
    assert isinstance(s["truncated_sections"], list)


def test_pack_integrity_flags_lost_task_section():
    pack = build_context_pack(
        user_id="u1", conversation_id="c1",
        task={"user_id": "someone-else", "goal": "不应泄漏"},
    )
    s = pack.summary()
    assert "task" in s["rejected_sections"]
    assert s["integrity"]["ok"] is False
    assert s["integrity"]["critical_rejected"] == ["task"]


def test_pack_respects_dynamic_max_chars(monkeypatch):
    monkeypatch.setenv("CONTEXT_MODEL_WINDOW_TOKENS", "8192")
    p = current_plan()
    pack = build_context_pack(
        user_id="u1", conversation_id="c1",
        task={"user_id": "u1", "conversation_id": "c1", "goal": "目标" * 2000},
        max_chars=p.pack_max_chars, budget=p.summary(),
    )
    assert pack.summary()["chars"] <= p.pack_max_chars
    assert pack.summary()["budget"]["max_chars"] == p.pack_max_chars
