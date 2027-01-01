from contextvars import copy_context
from threading import Event

import pytest
from agent.model_admission import current_model_budget, reserve_model_call, native_model_call
from agent.provider_runtime import llm_transport_attempt
from agent.run_context import RunContext, RunScopeError, activate_run
from agent.tool_runtime import RunBudget, BudgetedLLM, RuntimeLimit
from agent.trace import JobCancelled


def test_standalone_proxy_shares_transport_budget():
    calls = []
    class Client:
        def chat(self, *args, **kwargs):
            with native_model_call():
                for _ in range(3):
                    with llm_transport_attempt(10):
                        calls.append(1)
    budget = RunBudget(max_llm_transport_attempts=2)
    with pytest.raises(RuntimeLimit) as exc:
        BudgetedLLM(Client(), budget).chat([])
    assert exc.value.code == 'LLM_TRANSPORT_BUDGET'
    assert (budget.model_calls, budget.llm_transport_attempts, len(calls)) == (1, 2, 2)


def test_closed_copied_reservation_cannot_escape_budget():
    with reserve_model_call(RunBudget(max_llm_transport_attempts=0)):
        copied = copy_context()
    with pytest.raises(RunScopeError):
        copied.run(current_model_budget)
    assert current_model_budget() is None


def test_active_run_reuses_same_budget():
    b = RunBudget(max_llm_transport_attempts=1)
    with activate_run(RunContext('synthetic', budget=b)):
        with reserve_model_call(b):
            assert current_model_budget() is b
            with llm_transport_attempt(10):
                pass
    assert b.model_calls == b.llm_transport_attempts == 1


def test_standalone_cancellation_wins_on_late_failure():
    signal = Event()
    b = RunBudget(cancel_event=signal)
    with pytest.raises(JobCancelled):
        with reserve_model_call(b):
            with llm_transport_attempt(10):
                signal.set()
                raise ValueError('synthetic transport failure')


def test_standalone_deadline_limits_timeout_and_late_return():
    clock = [0.0]
    b = RunBudget(timeout_seconds=2, clock=lambda: clock[0])
    with pytest.raises(RuntimeLimit) as exc:
        with reserve_model_call(b):
            with llm_transport_attempt(20) as timeout:
                assert timeout == 2
                clock[0] = 2
    assert exc.value.code == 'RUN_DEADLINE'


def test_unreserved_legacy_hook_remains_available():
    with llm_transport_attempt(10) as timeout:
        assert timeout == 10


def test_real_sdk_adapter_retry_stops_at_standalone_cap(monkeypatch):
    import llm.client as client_module
    from tests.test_llm_transport_loop15 import sdk_client, MESSAGES
    calls = []
    monkeypatch.setattr(client_module.time, 'sleep', lambda _: None)
    def fail(**kwargs):
        calls.append(kwargs)
        raise TimeoutError('synthetic')
    client = sdk_client(client_module.DeepSeekClient, fail)
    budget = RunBudget(max_llm_transport_attempts=1)
    with pytest.raises(RuntimeLimit) as exc:
        BudgetedLLM(client, budget).chat(MESSAGES)
    assert exc.value.code == 'LLM_TRANSPORT_BUDGET'
    assert len(calls) == budget.llm_transport_attempts == budget.model_calls == 1
