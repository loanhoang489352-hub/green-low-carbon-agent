"""2026-10 内测修复:历史会话 / 新对话 / 合理历史注入 / 中止 / 真 token 流。

覆盖:
  1. STM.list_conversations 按 user_id 过滤 + preview 取首条用户消息
  2. ConversationStore.new_conversation 强制分叉(不复用最近会话)
  3. _compact_history 折叠成"摘要 + 最近 N 条"(不再盲灌 10 条)
  4. ChatJobStore.cancel → poll 立即呈现 cancelled,且不再挡住下一条
  5. MockLLMClient.chat_stream 逐片 yield
  6. job worker 把 delta 事件按游标增量下发
"""
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root / "src"))

import pytest


@pytest.fixture
def stm(tmp_path, monkeypatch):
    db = tmp_path / "stm.db"
    monkeypatch.setattr("paths.SHORT_TERM_DB", db)
    monkeypatch.setattr("memory.short_term.SHORT_TERM_DB", db, raising=False)
    from memory.short_term import ShortTermMemory, reset_short_term_memory

    reset_short_term_memory()
    yield ShortTermMemory(db_path=str(db))
    reset_short_term_memory()


class TestConversationList:
    def test_lists_only_own_conversations_newest_first(self, stm):
        stm.set_conversation_user("c-alice-1", "alice")
        stm.add_message("c-alice-1", "user", "家里电费太高怎么办")
        stm.add_message("c-alice-1", "assistant", "我们看看空调")
        stm.set_conversation_user("c-bob", "bob")
        stm.add_message("c-bob", "user", "bob 的会话")
        stm.set_conversation_user("c-alice-2", "alice")
        stm.add_message("c-alice-2", "user", "第二个会话")

        items = stm.list_conversations("alice")
        ids = [i["conversation_id"] for i in items]
        assert set(ids) == {"c-alice-1", "c-alice-2"}
        assert "c-bob" not in ids
        # 最近活动的排前面
        assert ids[0] == "c-alice-2"

    def test_preview_prefers_first_user_message(self, stm):
        stm.set_conversation_user("c1", "alice")
        stm.add_message("c1", "user", "第一条用户消息就是标题")
        stm.add_message("c1", "assistant", "助手回复")
        stm.add_message("c1", "user", "后面又说了一句")

        assert stm.get_conversation_preview("c1") == "第一条用户消息就是标题"
        assert stm.list_conversations("alice")[0]["preview"] == "第一条用户消息就是标题"

    def test_list_survives_reload_from_sqlite(self, stm, tmp_path):
        stm.set_conversation_user("c1", "alice")
        stm.add_message("c1", "user", "重启后还要能看到")
        from memory.short_term import ShortTermMemory

        fresh = ShortTermMemory(db_path=str(stm.db_path))
        assert [i["conversation_id"] for i in fresh.list_conversations("alice")] == ["c1"]

    def test_unknown_user_lists_nothing(self, stm):
        stm.set_conversation_user("c1", "alice")
        stm.add_message("c1", "user", "hi")
        assert stm.list_conversations("nobody") == []


class TestNewConversation:
    def test_new_conversation_does_not_reuse_latest(self):
        from agent.conversation_store import ConversationStore

        store = ConversationStore()
        try:
            store.reset()
            first = store.get_or_create("alice")
            # 不指定 id 时原本会复用最近会话
            assert store.get_or_create("alice").conversation_id == first.conversation_id
            # 「+ 新对话」必须分叉
            fresh = store.new_conversation("alice")
            assert fresh.conversation_id != first.conversation_id
            assert fresh.user_id == "alice"
        finally:
            store.reset()


class TestHistoryInjection:
    def _agent(self):
        from agent.core import GreenAgent

        return GreenAgent(use_llm=False, enable_rag=False, use_vector_db=False)

    def test_short_history_is_untouched(self):
        agent = self._agent()
        history = [{"role": "user", "content": "你好"}, {"role": "assistant", "content": "你好呀"}]
        assert agent._compact_history(history, keep_last_n=6) == history

    def test_long_history_folds_older_turns_into_one_summary(self):
        agent = self._agent()
        history = []
        for i in range(12):
            history.append({"role": "user", "content": f"第{i}个问题"})
            history.append({"role": "assistant", "content": f"第{i}个回答"})

        out = agent._compact_history(history, keep_last_n=6)
        # 1 条摘要 + 最近 6 条原文
        assert len(out) == 7
        assert out[0]["role"] == "system"
        assert "早前对话摘要" in out[0]["content"]
        assert "第0个问题" in out[0]["content"]
        assert out[-1]["content"] == "第11个回答"
        # 远早于窗口的原文不再逐条出现
        assert not any(m.get("content") == "第2个问题" for m in out[1:])

    def test_recent_history_limits_turns_by_default(self, stm, monkeypatch):
        from agent.core import GreenAgent

        stm.set_conversation_user("conv", "alice")
        for i in range(10):
            stm.add_message("conv", "user", f"问题{i}")
            stm.add_message("conv", "assistant", f"回答{i}")
        agent = GreenAgent(use_llm=False, enable_rag=False, use_vector_db=False)
        monkeypatch.setattr(agent, "short_term_memory", stm, raising=False)
        monkeypatch.setattr(agent, "conversation_store", agent.conversation_store, raising=False)

        out = agent._recent_conversation_history("conv", keep_turns=2)
        raw = [m for m in out if m["role"] != "system"]
        assert len(raw) == 4  # 2 轮 = 4 条
        assert out[0]["role"] == "system"
        assert raw[-1]["content"] == "回答9"


class TestCancel:
    def _store(self):
        from server.chat_jobs import ChatJobStore

        return ChatJobStore()

    def test_cancel_reports_cancelled_and_releases_only_after_worker_exit(self):
        from server.errors import APIError
        store = self._store()
        started = threading.Event()
        release = threading.Event()

        def run(emit, on_delta, cancel_event):
            started.set()
            release.wait(3)
            return {"message": "never delivered"}

        job_id = store.start("alice", run)
        assert started.wait(2)
        assert store.poll("alice", job_id)["status"] == "running"
        assert store.cancel("alice", job_id) is True
        # 不等 worker 退出,立刻对客户端呈现"已停止"
        assert store.poll("alice", job_id)["status"] == "cancelled"
        # A signal cannot interrupt the provider's blocking call. Keep this
        # account reserved until real work exits, avoiding overlapping writes.
        try:
            with pytest.raises(APIError):
                store.start("alice", lambda emit: {"message": "too early"})
        finally:
            release.set()
        deadline = time.monotonic() + 2
        while True:
            try:
                second = store.start("alice", lambda emit: {"message": "ok"})
                break
            except APIError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.01)
        assert second != job_id

    def test_cancel_is_owner_scoped(self):
        from server.errors import APIError

        store = self._store()
        job_id = store.start("alice", lambda emit, on_delta, cancel_event: {"message": "x"})
        with pytest.raises(APIError):
            store.cancel("bob", job_id)

    def test_worker_stops_emitting_after_cancel(self):
        store = self._store()
        entered = threading.Event()
        emitted = []

        def run(emit, on_delta, cancel_event):
            for i in range(100):
                entered.set()
                emit({"step": "llm", "i": i})
                emitted.append(i)
                time.sleep(0.01)
            return {"message": "done"}

        job_id = store.start("alice", run)
        assert entered.wait(2)
        store.cancel("alice", job_id)
        time.sleep(0.2)
        assert len(emitted) < 100  # worker 没跑完 100 步就退出
        assert store.poll("alice", job_id)["status"] == "cancelled"

    def test_cancel_after_completion_is_noop(self):
        store = self._store()
        job_id = store.start("alice", lambda emit, on_delta, cancel_event: {"message": "ok"})
        for _ in range(50):
            if store.poll("alice", job_id)["status"] == "done":
                break
            time.sleep(0.02)
        assert store.cancel("alice", job_id) is False


class TestStreaming:
    def test_mock_chat_stream_yields_incrementally(self):
        from llm.client import MockLLMClient

        client = MockLLMClient()
        pieces = list(client.chat_stream([{"role": "user", "content": "碳足迹是什么"}]))
        assert len(pieces) > 1
        assert "".join(pieces) == client.chat([{"role": "user", "content": "碳足迹是什么"}]).content

    def test_job_delivers_delta_events_incrementally(self):
        store = self._store = None
        from server.chat_jobs import ChatJobStore

        store = ChatJobStore()

        def run(emit, on_delta, cancel_event):
            for piece in ["绿色", "低碳", "生活", "从今天开始"]:
                on_delta(piece)
                time.sleep(0.02)
            return {"message": "绿色低碳生活从今天开始"}

        job_id = store.start("alice", run)
        seen_text = ""
        cursor = 0
        deadline = time.time() + 5
        while time.time() < deadline:
            payload = store.poll("alice", job_id, after=cursor)
            cursor = payload["cursor"]
            for entry in payload["events"]:
                if entry.get("type") == "delta":
                    seen_text += entry["text"]
            if payload["status"] == "done":
                break
            time.sleep(0.02)
        assert seen_text == "绿色低碳生活从今天开始"

    def test_legacy_single_arg_runner_still_supported(self):
        """旧的一参 run(on_step) 不能因为新增 on_delta/cancel_event 就失效。"""
        from server.chat_jobs import ChatJobStore

        store = ChatJobStore()
        job_id = store.start("alice", lambda emit: {"message": "legacy"})
        for _ in range(50):
            payload = store.poll("alice", job_id)
            if payload["status"] == "done":
                break
            time.sleep(0.02)
        assert payload["status"] == "done"
        assert payload["result"]["message"] == "legacy"
