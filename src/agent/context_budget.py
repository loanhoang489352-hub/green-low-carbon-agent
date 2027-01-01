"""Dynamic model-context budget with separate trigger and target lines.

The budget is derived from the active model window minus the output reserve,
safety margin and expected next-step growth.  The legacy static ceilings
(MODERN_HISTORY_BUDGET_TOKENS and CONTEXT_PACK_MAX_CHARS) stay as hard caps:
with the default window they are returned unchanged, so existing behaviour and
answer quality are preserved; a smaller configured window scales down instead
of overflowing the model context.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

DEFAULT_MODEL_WINDOW_TOKENS = 32768
DEFAULT_OUTPUT_RESERVE_TOKENS = 4096
DEFAULT_SAFETY_TOKENS = 2048
DEFAULT_NEXT_GROWTH_TOKENS = 0
MIN_INPUT_BUDGET_TOKENS = 1024
MIN_HISTORY_BUDGET_TOKENS = 768
MIN_PACK_CHARS = 768


def _env_int(name, default):
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class ContextBudgetPlan:
    model_window_tokens: int
    output_reserve_tokens: int
    safety_tokens: int
    next_growth_tokens: int
    input_budget_tokens: int
    trigger_tokens: int
    target_tokens: int
    history_budget_tokens: int
    pack_max_chars: int

    def should_compress(self, estimated_tokens: int) -> bool:
        """Soft trigger: compress once the estimated assembled input crosses it."""
        return int(estimated_tokens) > self.trigger_tokens

    def summary(self):
        return {
            "model_window_tokens": self.model_window_tokens,
            "output_reserve_tokens": self.output_reserve_tokens,
            "safety_tokens": self.safety_tokens,
            "next_growth_tokens": self.next_growth_tokens,
            "input_budget_tokens": self.input_budget_tokens,
            "trigger_tokens": self.trigger_tokens,
            "target_tokens": self.target_tokens,
            "history_budget_tokens": self.history_budget_tokens,
            "pack_max_chars": self.pack_max_chars,
        }


def plan(history_cap_tokens=None, pack_cap_chars=None):
    """Return the effective budget plan; static ceilings remain hard caps."""
    from agent.context_compactor import MODERN_HISTORY_BUDGET_TOKENS
    from agent.context_pack import CONTEXT_PACK_MAX_CHARS

    history_cap = MODERN_HISTORY_BUDGET_TOKENS if history_cap_tokens is None else int(history_cap_tokens)
    pack_cap = CONTEXT_PACK_MAX_CHARS if pack_cap_chars is None else int(pack_cap_chars)

    window = _env_int("CONTEXT_MODEL_WINDOW_TOKENS", DEFAULT_MODEL_WINDOW_TOKENS)
    output = min(_env_int("CONTEXT_OUTPUT_RESERVE_TOKENS", DEFAULT_OUTPUT_RESERVE_TOKENS), window // 2)
    safety = min(_env_int("CONTEXT_SAFETY_TOKENS", DEFAULT_SAFETY_TOKENS), window // 4)
    growth = _env_int("CONTEXT_NEXT_GROWTH_TOKENS", DEFAULT_NEXT_GROWTH_TOKENS)
    growth = min(growth, max(0, window - output - safety - MIN_INPUT_BUDGET_TOKENS))

    input_budget = max(MIN_INPUT_BUDGET_TOKENS, window - output - safety)
    # Leave room for the next step's growth at the trigger, and aim the
    # post-compaction target clearly below it (hysteresis against re-triggering).
    trigger = max(MIN_INPUT_BUDGET_TOKENS, input_budget - growth)
    target = max(MIN_INPUT_BUDGET_TOKENS, int(trigger * 0.75))

    history_budget = min(history_cap, max(MIN_HISTORY_BUDGET_TOKENS, int(target * 35 // 100)))
    pack_chars = min(pack_cap, max(MIN_PACK_CHARS, int(input_budget * 9 // 10)))
    return ContextBudgetPlan(
        model_window_tokens=window,
        output_reserve_tokens=output,
        safety_tokens=safety,
        next_growth_tokens=growth,
        input_budget_tokens=input_budget,
        trigger_tokens=trigger,
        target_tokens=target,
        history_budget_tokens=history_budget,
        pack_max_chars=pack_chars,
    )


def current_plan():
    return plan()


_DEFAULT_PROTECTED_MARKERS = (
    "[本会话任务资料",
    '"section":"task"',
    "[本轮按需加载技能指引]",
    "[已激活技能硬约束]",
    "[当前任务核心约束]",
)
_DROPPABLE_PACK_SECTIONS = (
    '"section":"experience"',
    '"section":"wiki"',
    '"section":"memories"',
    '"section":"knowledge"',
    '"section":"working_memory"',
    '"section":"profile"',
)


def estimate_request_tokens(messages, *, tools=None) -> dict:
    """Estimate total input tokens across system, ContextPack, history, user, and tool schemas."""
    import json
    from agent.context_compactor import estimate_tokens, _message_tokens

    msg_tokens = sum(_message_tokens(m) for m in (messages or []))
    tools_tokens = 0
    if tools:
        try:
            serialized = json.dumps(tools, ensure_ascii=False, separators=(",", ":"), default=str)
        except Exception:
            serialized = str(tools)
        tools_tokens = estimate_tokens(serialized)
    return {
        "messages_tokens": msg_tokens,
        "tools_tokens": tools_tokens,
        "total_input_tokens": msg_tokens + tools_tokens,
    }


def _is_protected_message(idx: int, total: int, msg: dict, markers: tuple[str, ...]) -> bool:
    role = msg.get("role") if isinstance(msg, dict) else None
    content = str(msg.get("content") or "") if isinstance(msg, dict) else str(msg)
    if idx == 0 and role == "system":
        return True
    if idx == total - 1 and role == "user":
        return True
    if role == "system" and any(marker in content for marker in markers):
        return True
    return False


def guard_model_request(messages, *, tools=None, budget_plan: ContextBudgetPlan | None = None,
                        protected_markers: tuple[str, ...] | None = None):
    """Enforce final-request token budget across messages + tools while keeping core constraints intact.

    Never silently drops active task core constraints or activated skill hard constraints.
    Trims oldest droppable history turns first, then lower-priority ContextPack sections.
    """
    from copy import deepcopy
    from agent.context_compactor import _message_tokens, _clip_text

    active_plan = budget_plan or current_plan()
    markers = tuple(protected_markers) if protected_markers is not None else _DEFAULT_PROTECTED_MARKERS
    working = [deepcopy(m) for m in (messages or [])]
    before = estimate_request_tokens(working, tools=tools)
    budget_limit = active_plan.input_budget_tokens
    dropped_indices: list[int] = []
    trimmed_count = 0

    def _over():
        return estimate_request_tokens(working, tools=tools)["total_input_tokens"] > budget_limit

    if _over():
        # Phase 1: drop oldest droppable non-system history messages (user/assistant) except final user turn
        while _over():
            total_len = len(working)
            drop_at = None
            for i, m in enumerate(working):
                if _is_protected_message(i, total_len, m, markers):
                    continue
                if isinstance(m, dict) and m.get("role") in ("user", "assistant"):
                    drop_at = i
                    break
            if drop_at is None:
                break
            working.pop(drop_at)
            dropped_indices.append(drop_at)

    if _over():
        # Phase 2: drop lower-priority ContextPack sections in reverse priority order
        for section_tag in _DROPPABLE_PACK_SECTIONS:
            if not _over():
                break
            idx = 0
            while idx < len(working) and _over():
                m = working[idx]
                if not _is_protected_message(idx, len(working), m, markers):
                    content = str(m.get("content") or "") if isinstance(m, dict) else ""
                    if m.get("role") == "system" and section_tag in content:
                        working.pop(idx)
                        dropped_indices.append(idx)
                        continue
                idx += 1

    if _over():
        # Phase 3: drop any remaining non-protected system messages
        idx = 0
        while idx < len(working) and _over():
            m = working[idx]
            if not _is_protected_message(idx, len(working), m, markers):
                working.pop(idx)
                dropped_indices.append(idx)
                continue
            idx += 1

    if _over():
        # Phase 4: clip oversized primary system prompt or final user message ONLY while leaving
        # task/skill hard-constraint messages completely intact.
        for i, m in enumerate(working):
            if not _over():
                break
            if not isinstance(m, dict):
                continue
            content = str(m.get("content") or "")
            if any(marker in content for marker in markers):
                continue
            if _message_tokens(m) > 256:
                excess = estimate_request_tokens(working, tools=tools)["total_input_tokens"] - budget_limit
                target_tok = max(128, _message_tokens(m) - excess - 16)
                clipped = _clip_text(content, target_tok)
                if clipped != content:
                    m["content"] = clipped
                    trimmed_count += 1

    after = estimate_request_tokens(working, tools=tools)
    protected_present = [
        marker for marker in markers
        if any(isinstance(m, dict) and marker in str(m.get("content") or "") for m in working)
    ]
    report = {
        "input_budget_tokens": budget_limit,
        "output_reserve_tokens": active_plan.output_reserve_tokens,
        "safety_tokens": active_plan.safety_tokens,
        "before_tokens": before["total_input_tokens"],
        "after_tokens": after["total_input_tokens"],
        "tools_tokens": after["tools_tokens"],
        "within_budget": after["total_input_tokens"] <= budget_limit,
        "trimmed": bool(dropped_indices or trimmed_count),
        "dropped_messages": len(dropped_indices),
        "clipped_messages": trimmed_count,
        "protected_markers_preserved": protected_present,
    }
    return working, report
