"""Request-local shared execution and real enhanced-turn cancellation regressions."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
import json

import pytest

from agent.run_context import (RunContext, RunScopeError, activate_run, current_run,
    bind_run_conversation, scoped_agent_run, admit_model, admit_tool)
from agent.tool_runtime import BoundedToolRuntime, RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat


def test_nested_domain_reuses_identity_and_admission_budget():
    seen = []

    @scoped_agent_run
    def inner(user_id, conversation_id=None):
        seen.append(current_run())
        admit_model()
        return SimpleNamespace(personalization_info={})

    @scoped_agent_run
    def outer(user_id, conversation_id=None):
        bind_run_conversation(user_id, "synthetic-chat")
        seen.append(current_run())
        admit_tool()
        return inner(user_id, "synthetic-chat")

    result = outer("synthetic-a")
    assert seen[0] is seen[1]
    assert result.personalization_info["run"]["budget"]["model_calls"] == 1
    assert result.personalization_info["run"]["budget"]["tool_calls"] == 1
    assert result.personalization_info["run"]["status"] == "done"
    assert "synthetic-a" not in json.dumps(result.personalization_info["run"])
    assert current_run() is None


@pytest.mark.parametrize(("owner", "conversation"), [("other-owner", "chat-a"), ("synthetic-a", "other-chat")])
def test_nested_scope_cannot_change_owner_or_conversation(owner, conversation):
    @scoped_agent_run
    def operation(user_id, conversation_id=None):
        pytest.fail("wrong scope reached domain work")

    with pytest.raises(RunScopeError):
        with activate_run(RunContext("synthetic-a", "chat-a")):
            operation(owner, conversation)
    assert current_run() is None


def test_explicit_new_conversation_does_not_bind_the_old_requested_id():
    @scoped_agent_run
    def operation(user_id, conversation_id=None, start_new=False):
        bind_run_conversation(user_id, "new-chat")
        return SimpleNamespace(personalization_info={})

    assert operation("synthetic-a", "old-chat", start_new=True).personalization_info["run"]["status"] == "done"


def test_initial_stop_does_not_start_work_or_leak_context():
    stop = Event()
    stop.set()

    @scoped_agent_run
    def operation(user_id, cancel_event=None):
        pytest.fail("stopped turn started work")

    with pytest.raises(JobCancelled):
        operation("synthetic-a", cancel_event=stop)
    assert current_run() is None


def test_parent_model_limit_cannot_be_reset_by_nested_operation():
    @scoped_agent_run
    def operation(user_id, conversation_id=None):
        admit_model()
        return SimpleNamespace(personalization_info={})

    context = RunContext("synthetic-a", budget=RunBudget(max_model_calls=1))
    with pytest.raises(RuntimeLimit) as error:
        with activate_run(context):
            operation("synthetic-a")
            operation("synthetic-a")
    assert error.value.code == "MODEL_CALL_BUDGET"
    assert context.budget.model_calls == 1 and context.status == "failed"
    assert current_run() is None


def test_expired_run_does_not_admit_new_tool():
    clock = [0.0]
    context = RunContext("synthetic-a", budget=RunBudget(timeout_seconds=2, clock=lambda: clock[0]))
    with pytest.raises(RuntimeLimit) as error:
        with activate_run(context):
            admit_model()
            clock[0] = 3.0
            admit_tool()
    assert error.value.code == "RUN_DEADLINE"
    assert context.budget.model_calls == 1 and context.budget.tool_calls == 0


def test_run_contexts_are_isolated_between_accounts_and_threads():
    barrier = Barrier(2)

    def operation(owner):
        context = RunContext(owner)
        with activate_run(context):
            barrier.wait(timeout=2)
            assert current_run() is context
            admit_tool()
        assert current_run() is None
        return context.run_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(operation, owner) for owner in ("synthetic-a", "synthetic-b")]
        assert len({future.result(timeout=3) for future in futures}) == 2


def test_existing_tool_runtime_propagates_current_execution_context():
    runtime = BoundedToolRuntime(max_workers=1)
    context = RunContext("synthetic-a")
    try:
        with activate_run(context):
            assert runtime.execute(lambda: current_run().run_id, timeout_seconds=1) == context.run_id
    finally:
        runtime.shutdown()


def test_cancelled_task_save_does_not_even_open_database(tmp_path):
    from agent.routing.demand import DialogueStateStore
    context = RunContext("synthetic-a", "synthetic-chat")
    target = tmp_path / "not-created.db"
    with pytest.raises(JobCancelled):
        with activate_run(context):
            context.cancel_event.set()
            DialogueStateStore(target).save("synthetic-a", "synthetic-chat", {})
    assert not target.exists()


def test_cross_scope_task_save_is_rejected_even_without_a_task_envelope(tmp_path):
    from agent.routing.demand import DialogueStateStore
    target = tmp_path / "not-created.db"
    with pytest.raises(RunScopeError):
        with activate_run(RunContext("synthetic-a", "synthetic-chat")):
            DialogueStateStore(target).save("synthetic-b", "synthetic-chat", {})
    assert not target.exists()


def test_real_travel_entry_uses_one_run_for_proposal_and_provider_work(itinerary_chat):
    agent, _, _, _ = itinerary_chat
    result = agent.chat_enhanced("synthetic-a", "杭州两日游", start_new=True)
    run = result.personalization_info["run"]
    assert run["status"] == "waiting_user"
    assert result.personalization_info["runtime"]["next_input"] == "confirm_stop"
    assert result.tool_result["report_allowed"] is False
    assert run["budget"]["model_calls"] == 1 and run["budget"]["tool_calls"] == 1
    assert result.tool_result["itinerary"]["coverage"]["places_verified"] > 0
    assert current_run() is None


def test_real_travel_stop_after_proposal_blocks_map_and_history(itinerary_chat):
    agent, provider, _, _ = itinerary_chat
    stop, captured = Event(), []

    class Generator:
        def generate_with_llm(self, *args, **kwargs):
            captured.append(current_run())
            stop.set()
            return "## 第1天\n- 地点：西湖博物馆 → 断桥"

    agent.response_generator = Generator()
    with pytest.raises(JobCancelled):
        agent.chat_enhanced("synthetic-a", "杭州一日游", start_new=True, cancel_event=stop)
    assert not provider.requests
    assert captured[0].status == "cancelled"
    assert not agent.short_term_memory.get_conversation_history(captured[0].conversation_id)
    assert current_run() is None


def test_real_household_stop_after_model_blocks_plan_and_history(chat, monkeypatch):
    import llm
    from agent.energy import household_store
    agent, _ = chat
    stop, captured, saved = Event(), [], []
    monkeypatch.setenv("ENERGY_LLM_EXPLANATION", "true")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-model-key")

    class Client:
        model = "controlled-provider-response"

        def chat(self, messages, **options):
            captured.append(current_run())
            stop.set()
            return SimpleNamespace(content=json.dumps({"explanation": "优先维护已有冰箱。",
                "selected_action_ids": ["fridge_temp_setting"], "confidence": .7}, ensure_ascii=False), error=None)

    monkeypatch.setattr(llm, "get_llm_client", lambda *args, **kwargs: Client())
    monkeypatch.setattr(household_store, "save_plan_variant", lambda *args, **kwargs: saved.append(args) or True)
    with pytest.raises(JobCancelled):
        agent.chat_enhanced("synthetic-a", "我家3人住北京，有空调和冰箱，月电费250元，不用燃气，给我家庭节能方案",
                            start_new=True, cancel_event=stop)
    assert len(captured) == 1 and captured[0].budget.model_calls == 1
    assert not saved
    assert not agent.short_term_memory.get_conversation_history(captured[0].conversation_id)
    assert current_run() is None


def test_budget_cancellation_interrupts_react_before_first_model():
    from agent.tool_dispatcher import run_react_loop
    stop = Event()
    stop.set()
    client = SimpleNamespace(chat=lambda *a, **kw: pytest.fail("stopped ReAct called provider"))
    with pytest.raises(JobCancelled):
        run_react_loop([{"role": "user", "content": "synthetic"}], client,
                       tool_names=[], budget=RunBudget(cancel_event=stop))
