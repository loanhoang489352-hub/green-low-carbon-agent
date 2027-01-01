import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.run_journal import _budget, _ERRORS
from agent.trace import JobCancelled


def test_default_preserves_retries_and_logical_budget():
    b = RunBudget(max_model_calls=1)
    b.before_model()
    for _ in range(8):
        b.before_llm_transport()
    assert b.model_calls == 1 and b.llm_transport_attempts == 8
    assert 'max_llm_transport_attempts' not in b.summary()


def test_explicit_budget_is_sticky_and_not_refunded():
    b = RunBudget(max_llm_transport_attempts=2)
    b.before_model()
    b.before_llm_transport()
    b.before_llm_transport()
    for call in (b.before_llm_transport, b.before_model, b.before_tool):
        with pytest.raises(RuntimeLimit) as exc:
            call()
        assert exc.value.code == 'LLM_TRANSPORT_BUDGET'
    assert b.llm_transport_attempts == 2
    stored = json.loads(_budget(b.summary()))
    assert stored['max_llm_transport_attempts'] == 2
    assert stored['stop_code'] == 'LLM_TRANSPORT_BUDGET'
    assert 'LLM_TRANSPORT_BUDGET' in _ERRORS


@pytest.mark.parametrize('limit', [-1, True, 1.5, '2'])
def test_invalid_limits(limit):
    with pytest.raises(ValueError):
        RunBudget(max_llm_transport_attempts=limit)


def test_zero_cancel_and_deadline():
    signal = Event()
    signal.set()
    b = RunBudget(max_llm_transport_attempts=0, cancel_event=signal)
    with pytest.raises(JobCancelled):
        b.before_llm_transport()
    assert b.llm_transport_attempts == 0
    now = [0.0]
    b = RunBudget(timeout_seconds=1, clock=lambda: now[0], max_llm_transport_attempts=0)
    now[0] = 1
    with pytest.raises(RuntimeLimit) as exc:
        b.before_llm_transport()
    assert exc.value.code == 'RUN_DEADLINE'
    with pytest.raises(RuntimeLimit) as exc:
        RunBudget(max_llm_transport_attempts=0).before_llm_transport()
    assert exc.value.code == 'LLM_TRANSPORT_BUDGET'


def test_parallel_admission():
    b = RunBudget(max_llm_transport_attempts=5)
    def attempt(_):
        try:
            b.before_llm_transport()
            return 1
        except RuntimeLimit:
            return 0
    with ThreadPoolExecutor(max_workers=12) as pool:
        assert sum(pool.map(attempt, range(40))) == 5
    assert b.llm_transport_attempts == 5


def test_hook_rejects_before_native_body():
    from agent.run_context import RunContext, activate_run
    from agent.provider_runtime import llm_transport_attempt
    b = RunBudget(max_llm_transport_attempts=1)
    context = RunContext('synthetic', budget=b)
    calls = []
    with pytest.raises(RuntimeLimit) as exc:
        with activate_run(context):
            with llm_transport_attempt(10):
                calls.append('first')
            with llm_transport_attempt(10):
                calls.append('second')
    assert exc.value.code == 'LLM_TRANSPORT_BUDGET'
    assert calls == ['first'] and b.llm_transport_attempts == 1
