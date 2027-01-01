"""True end-to-end streaming backend tests (2027-01-01):
1. Multi-chunk incremental arrival via chat_stream / chat_stream_with_tools (never buffered as one full blob).
2. Real-time stage, tool_start/tool_done, delta, and context_usage event ordering in StreamRunStore.
3. Immediate cancel_event abort stops consuming upstream stream chunks without losing already-emitted text.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace
import pytest

from agent.tool_dispatcher import run_react_loop
from agent.trace import JobCancelled


class _TrueStreamLLM:
    """Fake upstream provider yielding chunks one by one and counting consumption."""

    def __init__(self, chunks, *, cancel_after=None, cancel_event=None):
        self.chunks = list(chunks)
        self.consumed = 0
        self.closed = False
        self.chat_called = False
        self._cancel_after = cancel_after
        self._cancel_event = cancel_event

    def chat(self, *args, **kwargs):
        self.chat_called = True
        return SimpleNamespace(content="".join(self.chunks), tool_calls=None, reasoning="", error=None)

    def chat_stream(self, messages, **kwargs):
        def _gen():
            try:
                for idx, chunk in enumerate(self.chunks):
                    self.consumed += 1
                    yield chunk
                    if self._cancel_after is not None and idx + 1 >= self._cancel_after and self._cancel_event is not None:
                        self._cancel_event.set()
            finally:
                self.closed = True
        return _gen()

    def chat_stream_with_tools(self, messages, *, tools=None, tool_choice="auto", on_delta=None, cancel_event=None, trace_id=None, **kwargs):
        parts = []
        it = self.chat_stream(messages, trace_id=trace_id)
        try:
            for piece in it:
                if cancel_event is not None and cancel_event.is_set():
                    raise JobCancelled()
                parts.append(piece)
                if callable(on_delta):
                    on_delta(piece)
        finally:
            it.close()
        resp = SimpleNamespace(content="".join(parts), tool_calls=None, reasoning="", error=None, _streamed=True)
        return resp


def test_tool_dispatcher_true_token_streaming_no_tools():
    llm = _TrueStreamLLM(["低碳", "出行", "建议：", "优先地铁。"])
    received = []
    res = run_react_loop(
        [{"role": "user", "content": "怎么去最环保"}],
        llm,
        tool_names=[],
        on_delta=lambda piece: received.append(piece),
    )
    assert res["success"] is True
    assert llm.chat_called is False, "Must use chat_stream, not blocking chat()"
    assert received == ["低碳", "出行", "建议：", "优先地铁。"]
    assert res["content"] == "低碳出行建议：优先地铁。"


def test_tool_dispatcher_true_token_streaming_with_tools_no_fake_reemit():
    llm = _TrueStreamLLM(["第一片", "第二片", "第三片"])
    received = []
    res = run_react_loop(
        [{"role": "user", "content": "查一下节电建议"}],
        llm,
        tool_names=["knowledge_retrieval"],
        on_delta=lambda piece: received.append(piece),
    )
    assert res["success"] is True
    assert llm.chat_called is False
    # Must NOT duplicate via post-hoc splitlines()!
    assert received == ["第一片", "第二片", "第三片"]


def test_tool_dispatcher_cancel_event_immediately_aborts_upstream_stream():
    cancel = threading.Event()
    llm = _TrueStreamLLM(
        ["片1", "片2", "片3", "片4", "片5"],
        cancel_after=2,
        cancel_event=cancel,
    )
    received = []
    with pytest.raises(JobCancelled):
        run_react_loop(
            [{"role": "user", "content": "长回答测试"}],
            llm,
            tool_names=[],
            on_delta=lambda piece: received.append(piece),
            cancel_event=cancel,
        )
    assert received == ["片1", "片2"]
    assert llm.consumed <= 3, f"Upstream stream should stop immediately, consumed={llm.consumed}"
    assert llm.closed is True, "Upstream iterator must be closed on cancel"


def test_execute_run_emits_stage_context_usage_and_incremental_deltas(tmp_path):
    from server.stream_runs import (
        EVENT_CONTEXT_USAGE,
        EVENT_DELTA,
        EVENT_STAGE,
        StreamRunStore,
        execute_run,
    )

    store = StreamRunStore(db_path=tmp_path / "runs.db")
    stream_id, _ = store.start_run(
        user_id="u-stream",
        client_run_id="c-run-1",
        request={"message": "北京明天怎么绿色通勤"},
    )

    class _FakeAgent:
        def chat_enhanced(self, user_id, message, conversation_id, *, trace=None, on_delta=None, cancel_event=None, **kw):
            if trace is not None:
                i1 = trace.start("memory", "读取用户记忆")
                trace.finish(i1)
                i2 = trace.start("tool", "调用出行规划工具")
                trace.finish(i2)
            for chunk in ("推荐", "地铁", "出行。"):
                on_delta(chunk)
            return SimpleNamespace(
                message="推荐地铁出行。",
                conversation_id="conv-1",
                intent="travel",
                suggestions=[],
                knowledge_refs=[],
                timestamp="2027-01-01T22:30:00",
                recommendations=[],
                tool_result=None,
                personalization_info={},
                profile_updates={},
                trace=[],
            )

    execute_run(stream_id, "u-stream", {"message": "北京明天怎么绿色通勤"}, _FakeAgent(), threading.Event(), store=store)
    events = store.events_since(stream_id, after=0)
    types = [e["type"] for e in events]
    assert EVENT_STAGE in types
    assert EVENT_CONTEXT_USAGE in types
    assert "tool_start" in types and "tool_done" in types
    deltas = [e["data"]["text"] for e in events if e["type"] == EVENT_DELTA]
    assert deltas == ["推荐", "地铁", "出行。"]
    usage_events = [e["data"] for e in events if e["type"] == EVENT_CONTEXT_USAGE]
    assert usage_events[-1]["used_tokens"] > 0
    assert usage_events[-1]["max_tokens"] > 0
    assert 1 <= usage_events[-1]["percent"] <= 100
