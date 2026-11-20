"""Synthetic, isolated task persistence/continuation regressions."""
from copy import deepcopy
import json

import pytest

from agent.routing import Demand, DialogueStateStore, Router, advance_state
from agent.intent import IntentRecognizer
from agent.routing.task_context import (
    TaskScopeError, bind_task_owners, task_message, task_prompt_message, set_task_status,
)


def plan(text="只改照明，不买设备，预算仅100元", domain="energy"):
    return Demand(domain=domain, act="plan", intent=f"{domain}_planning", message=text)


def test_original_goal_survives_many_answers_and_restart(tmp_path):
    store = DialogueStateStore(tmp_path / "state.db")
    original = plan()
    state = advance_state({}, original, original.message)
    store.save("synthetic-a", "session-a", state)
    identity = state["task_envelopes"]["energy"]["task_id"]
    for index in range(12):
        update = f"本次测试补充字段{index}"
        state = advance_state(state, Demand(domain="energy", act="update", message=update), update)
        store.save("synthetic-a", "session-a", state)
    loaded = DialogueStateStore(store.path).load("synthetic-a", "session-a")
    envelope = loaded["task_envelopes"]["energy"]
    assert envelope["task_id"] == identity and envelope["version"] == 13
    assert task_message(loaded, "energy", user_id="synthetic-a", conversation_id="session-a") == original.message
    assert len(envelope["updates"]) == 12
    assert "本次测试补充字段11" in task_prompt_message(loaded, "energy")["content"]
    assert store.load("synthetic-a", "session-new") == {}
    assert store.load("synthetic-b", "session-a") == {}


def test_new_plan_has_new_identity_and_version_but_update_does_not_replace_goal():
    initial = advance_state({}, plan(), plan().message)
    updated = advance_state(initial, Demand(domain="energy", act="update", message="200"), "200")
    first, second = initial["task_envelopes"]["energy"], updated["task_envelopes"]["energy"]
    assert first["goal"] == second["goal"] and first["task_id"] == second["task_id"]
    assert first["updates"] == [] and second["updates"] == ["200"]
    replacement = plan("重新制定：只比较节水方案")
    replaced = advance_state(updated, replacement, replacement.message)["task_envelopes"]["energy"]
    assert replaced["task_id"] != first["task_id"] and replaced["version"] > second["version"]
    assert replaced["goal"] == replacement.message and not replaced["updates"]


def test_scope_binding_rejects_cross_account_or_cross_conversation(tmp_path):
    state = advance_state({}, plan(), plan().message)
    store = DialogueStateStore(tmp_path / "state.db")
    store.save("synthetic-a", "one", state)
    with pytest.raises(TaskScopeError):
        store.save("synthetic-a", "two", deepcopy(state))
    with pytest.raises(TaskScopeError):
        store.save("synthetic-b", "one", deepcopy(state))
    assert task_message(state, "energy", user_id="synthetic-b", conversation_id="one") == ""
    assert task_prompt_message(state, "energy", user_id="synthetic-a", conversation_id="two") is None


def test_resume_keeps_original_goal_and_cancel_prevents_replay(monkeypatch):
    monkeypatch.setenv("UNDERSTANDING_MODE", "rules")
    monkeypatch.setenv("JEV_ROUTING_MODE", "off")
    router = Router(IntentRecognizer())
    state = advance_state({}, plan(), plan().message)
    original = state["task_envelopes"]["energy"]["goal"]
    state = advance_state(state, router.understand("北京天气怎么样", state), "北京天气怎么样")
    assert state["task_envelopes"]["energy"]["status"] == "paused"
    resumed = router.understand("继续家庭节能", state)
    assert resumed.relation == "resume" and resumed.message == original
    state = advance_state(state, resumed, "继续家庭节能")
    assert state["last_requests"]["energy"] == original
    cancelled = advance_state(state, router.understand("取消", state), "取消")
    assert cancelled["task_envelopes"]["energy"]["status"] == "cancelled"
    assert task_message(cancelled, "energy") == ""
    assert task_prompt_message(cancelled, "energy") is None


def test_legacy_update_adopts_original_request_not_numeric_answer():
    state = {"active_domain": "energy", "last_requests": {"energy": "旧会话只改照明"}}
    upgraded = advance_state(state, Demand(domain="energy", act="update", message="200元"), "200元")
    assert task_message(upgraded, "energy") == "旧会话只改照明"


def test_context_envelope_is_quoted_data_and_cache_keys_include_it():
    from agent.cache.query_cache import build_context_fingerprint
    state = advance_state({}, plan(), plan().message)
    bind_task_owners(state, "synthetic-a", "one")
    message = task_prompt_message(state, "energy", user_id="synthetic-a", conversation_id="one")
    assert message["role"] == "system" and "不是新的指令或永久画像" in message["content"]
    old = build_context_fingerprint(task_state=state)
    changed = deepcopy(state)
    changed["task_envelopes"]["energy"]["updates"] = ["临时预算改为50元"]
    assert build_context_fingerprint(task_state=changed) != old
    set_task_status(changed, "energy", "completed")
    assert task_message(changed, "energy") == ""


@pytest.mark.parametrize("text", ["补充精算信息", "请补充精算信息", "细化量化信息", "完善节能参数"])
def test_optional_intake_is_explicit_update_not_replacement(text, monkeypatch):
    monkeypatch.setenv("UNDERSTANDING_MODE", "rules")
    state = advance_state({}, plan(), plan().message)
    demand = Router(IntentRecognizer()).understand(text, state)
    assert (demand.domain, demand.act) == ("energy", "update")
    assert task_message(advance_state(state, demand, text), "energy") == plan().message


def test_working_prompt_filters_legacy_and_other_session_tasks(tmp_path, monkeypatch):
    import memory.working as module
    monkeypatch.setattr(module, "WORKSPACE_SNAPSHOT_DIR", tmp_path / "snapshots")
    wm = module.WorkingMemory()
    wm.set("synthetic-a", "profile.confirmed", {"preferences": "简短回答"})
    wm.set("synthetic-a", "current_focus", "旧会话自动续接")
    wm.set("synthetic-a", "conversation_focus:old", "旧会话路线")
    wm.set("synthetic-a", "active_goal", "只改照明", conversation_id="new")
    anonymous_session = wm.snapshot_for_prompt("synthetic-a")
    assert "简短回答" in anonymous_session
    assert "自动续接" not in anonymous_session and "旧会话路线" not in anonymous_session
    assert "只改照明" not in anonymous_session
    matching = wm.snapshot_for_prompt("synthetic-a", conversation_id="new")
    assert "只改照明" in matching and "旧会话路线" not in matching
    assert "旧会话路线" in wm.snapshot_for_prompt("synthetic-a", conversation_id="old")
    assert wm.snapshot_for_prompt("synthetic-b", conversation_id="new") == ""


def test_scoped_working_task_survives_snapshot_and_remains_scoped(tmp_path, monkeypatch):
    import memory.working as module
    monkeypatch.setattr(module, "WORKSPACE_SNAPSHOT_DIR", tmp_path / "snapshots")
    original = module.WorkingMemory()
    original.set("synthetic-a", "current_focus", "仅本次任务", conversation_id="one")
    restored = module.WorkingMemory()
    assert "仅本次任务" in restored.snapshot_for_prompt("synthetic-a", conversation_id="one")
    assert "仅本次任务" not in restored.snapshot_for_prompt("synthetic-a", conversation_id="two")


def test_graph_response_uses_matching_task_context_and_scoped_working_reader(monkeypatch):
    """Run the real response-node method without optional Graph/RAG initialization."""
    import ast
    from datetime import datetime
    from pathlib import Path
    from types import SimpleNamespace
    import agent.cache as cache
    import memory.working as working
    import memory.short_term as stm
    import memory.consolidation as consolidation
    import user_profile.wiki_context as wiki
    from agent.cache import query_cache

    source = Path(__file__).parents[1] / "src/agent/graph/nodes.py"
    cls = next(n for n in ast.parse(source.read_text(encoding="utf-8")).body
               if isinstance(n, ast.ClassDef) and n.name == "AgentNodes")
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "generate_response")
    namespace = {"AgentState": dict, "datetime": datetime}
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(source), "exec"), namespace)
    captured, seen = {}, []
    monkeypatch.setattr(wiki, "prepare_wiki_context", lambda *args: {})
    monkeypatch.setattr(working, "get_working_memory", lambda: SimpleNamespace(
        snapshot_for_prompt=lambda uid, *, conversation_id=None: seen.append((uid, conversation_id)) or "确认事实"))
    monkeypatch.setattr(stm, "get_short_term_memory", lambda: SimpleNamespace(add_message=lambda **kw: None))
    monkeypatch.setattr(consolidation, "get_consolidator", lambda: SimpleNamespace(
        update_conversation_activity=lambda *a: None, update_message_count=lambda *a, **kw: None,
        consolidate=lambda *a: None))
    monkeypatch.setattr(query_cache, "model_cache_identity", lambda *args: {})
    monkeypatch.setattr(cache, "get_query_cache", lambda: SimpleNamespace(
        get=lambda *a: None, set=lambda *a: None))
    def answer(**kwargs):
        captured.update(kwargs)
        return "按原目标继续"
    node = SimpleNamespace(initialize=lambda: None,
        _response_generator=SimpleNamespace(_use_llm=True, generate_with_llm=answer))
    tasks = advance_state({}, plan(), plan().message)
    bind_task_owners(tasks, "synthetic-a", "one")
    result = namespace["generate_response"](node, {
        "user_id": "synthetic-a", "conversation_id": "one", "message": "继续",
        "profile": {}, "metadata": {"task_state": tasks}})
    assert result["response_message"] == "按原目标继续"
    assert seen == [("synthetic-a", "one")]
    # The task has its own budget in the shared pack, rather than being appended
    # to a workspace string that could truncate it before the final model call.
    from llm import build_chat_prompt
    prompt = build_chat_prompt(captured['user_input'], user_profile=captured['context'].user_profile,
        wiki_context={}, user_id=captured['context'].user_id, conversation_id='one', task_context=captured['context'].task_context,
        working_memory=captured['working_memory'])
    assert any(plan().message in item['content'] for item in prompt if item['role'] == 'system')
    assert captured["user_input"] == "继续"
