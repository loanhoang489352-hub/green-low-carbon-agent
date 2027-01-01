"""Terminal budgets and shared travel HTTP attempts; all I/O is controlled."""
from threading import Event

import pytest

from agent.run_context import RunContext, activate_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from tests.test_agent_stage_tasks_loop11 import runtime


@pytest.mark.parametrize('kind,code', [('model','MODEL_CALL_BUDGET'),('tool','TOOL_CALL_BUDGET')])
def test_caught_quota_stop_cannot_be_reset_by_fallback(kind, code):
    budget = RunBudget(max_model_calls=0, max_tool_calls=0)
    with pytest.raises(RuntimeLimit): getattr(budget, 'before_' + kind)()
    budget.max_model_calls = budget.max_tool_calls = 100
    with pytest.raises(RuntimeLimit) as error: budget.check_time()
    assert error.value.code == code


def test_observed_deadline_cannot_be_undone_by_clock_rollback():
    clock = [0.0]; budget = RunBudget(timeout_seconds=1, clock=lambda: clock[0])
    clock[0] = 2
    with pytest.raises(RuntimeLimit): budget.check_time()
    clock[0] = 0
    with pytest.raises(RuntimeLimit) as error: budget.before_tool()
    assert error.value.code == 'RUN_DEADLINE' and budget.tool_calls == 0


def test_observed_cancel_is_not_reset_by_clearing_event():
    event = Event(); budget = RunBudget(cancel_event=event)
    event.set()
    with pytest.raises(JobCancelled): budget.check_time()
    event.clear()
    with pytest.raises(JobCancelled): budget.before_model()
    assert budget.model_calls == 0


@pytest.mark.parametrize('kind,code', [('model','MODEL_CALL_BUDGET'),('tool','TOOL_CALL_BUDGET')])
def test_real_itinerary_quota_stop_does_not_become_rule_fallback_or_saved_turn(runtime, monkeypatch, kind, code):
    # Exercise the generation boundary instead of stopping at automatic intake.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    import agent.run_context as run_module
    captured = []
    def create(*args, **kwargs):
        context = RunContext(*args, **kwargs, budget=RunBudget(**{'max_'+kind+'_calls': 0}))
        captured.append(context)
        return context
    monkeypatch.setattr(run_module, 'RunContext', create)
    with pytest.raises(RuntimeLimit) as error:
        runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True, command_id='e'*32)
    context = captured[0]
    assert error.value.code == code and context.status == 'failed'
    assert not runtime.agent.short_term_memory.get_conversation_history(context.conversation_id)
    task = runtime.agent._dialogue_store.load('synthetic-a', context.conversation_id).get('task_envelopes', {}).get('travel', {})
    assert not task.get('itinerary', {}).get('proposal')
    from agent.commands import read_command_status
    assert read_command_status('synthetic-a', 'e'*32)['status'] == 'failed'


def test_last_allowed_call_can_complete_and_new_budget_has_no_inherited_stop():
    budget = RunBudget(max_model_calls=1)
    budget.before_model(); budget.check_time()
    assert budget.model_calls == 1
    fresh = RunBudget(max_model_calls=1)
    fresh.before_model(); fresh.check_time()


def test_model_internal_fallback_cannot_clear_stop_before_candidate_commit(runtime, monkeypatch):
    # Exercise the generation boundary instead of stopping at automatic intake.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    import agent.run_context as run_module
    from agent.run_context import admit_model
    captured = []; chat = runtime.model.chat
    def create(*args, **kwargs):
        context = RunContext(*args, **kwargs, budget=RunBudget(max_model_calls=1))
        captured.append(context); return context
    def swallowed(*args, **kwargs):
        try: admit_model()
        except RuntimeLimit: pass
        return chat(*args, **kwargs)
    monkeypatch.setattr(run_module, 'RunContext', create)
    monkeypatch.setattr(runtime.model, 'chat', swallowed)
    with pytest.raises(RuntimeLimit) as stopped:
        runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', start_new=True, command_id='f'*32)
    assert stopped.value.code == 'MODEL_CALL_BUDGET' and captured[0].status == 'failed'
    assert len(runtime.model.calls) == 1 and not runtime.provider.requests
    assert not runtime.agent.short_term_memory.get_conversation_history(captured[0].conversation_id)
