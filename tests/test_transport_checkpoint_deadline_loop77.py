"""Synthetic slow durable checkpoints at the real transport preflight boundary."""
import asyncio
import sys
from types import SimpleNamespace

import pytest

import agent.llm_async as asynchronous
import agent.llm_stream as streaming
import agent.llm_wait as waiting
import agent.provider_runtime as transport
from agent.model_admission import native_model_call
from agent.run_context import RunContext, RunScopeError, activate_run
from agent.run_journal import RunJournalUnavailable
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled


@pytest.fixture
def rig(monkeypatch):
    clock, run_clock = [0.0], [0.0]
    fake = SimpleNamespace(monotonic=lambda:clock[0])
    for module in (waiting, asynchronous, streaming):
        monkeypatch.setattr(module, 'time', fake)
    pool = waiting.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(waiting, '_runtime', pool)
    context = RunContext('synthetic-loop77', 'synthetic-chat77',
        budget=RunBudget(timeout_seconds=10, clock=lambda:run_clock[0]))
    value = SimpleNamespace(clock=clock, run_clock=run_clock, pool=pool, context=context,
                            calls=[], preflights=0, closed=0, elapsed=0, fault=None, native_error=None,
                            journal_error=RunJournalUnavailable())
    code = transport.llm_transport_attempt.__wrapped__.__code__

    class Journal:
        def check_cancellation(self, *args):
            frame = sys._getframe(1)
            while frame is not None:
                if frame.f_code is code:
                    if not value.preflights:
                        value.preflights += 1
                        clock[0] += value.elapsed
                        if value.fault == 'cancel': raise JobCancelled()
                        if value.fault == 'run': run_clock[0] = 10
                        if value.fault == 'journal': raise value.journal_error
                    break
                frame = frame.f_back
        def finish(self, *args, **kwargs): pass
    context.journal = Journal()

    def native(timeout):
        value.calls.append(timeout)
        if value.native_error is not None: raise value.native_error
        return 'answer'

    class Raw:
        def __init__(self): self.parts = iter(['answer'])
        def __iter__(self): return self
        def __next__(self): return next(self.parts)
        def close(self): value.closed += 1

    def create(timeout):
        native(timeout)
        return Raw()

    async def async_native(timeout): return native(timeout)
    async def async_request():
        try: return await asynchronous.async_llm_operation(async_native, 1)
        finally: await asyncio.sleep(0)  # Let owned task completion return its slot.

    def invoke(mode):
        with activate_run(context), native_model_call():
            if mode == 'sync': return waiting.sync_llm_operation(native, 1)
            if mode == 'async': return asyncio.run(async_request())
            bound = streaming.open_sdk_stream(create, 1)
            try: return ''.join(bound)
            finally: bound.close()
    value.invoke = invoke
    yield value
    pool.shutdown(wait=True)


def assert_released(rig):
    rig.pool.shutdown(wait=True)
    budget = rig.context.budget
    assert (budget.llm_in_flight, budget.llm_async_in_flight, budget.llm_streams_in_flight) == (0, 0, 0)
    assert rig.pool._slots.acquire(blocking=False)
    rig.pool._slots.release()


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
@pytest.mark.parametrize('elapsed', [0.0, 0.25])
def test_preflight_elapsed_is_deducted_from_native_timeout(rig, mode, elapsed):
    rig.elapsed = elapsed
    assert rig.invoke(mode) == 'answer'
    assert_released(rig)
    assert rig.preflights == 1
    assert rig.calls == [pytest.approx(1-elapsed)]
    assert rig.context.budget.model_calls == rig.context.budget.llm_transport_attempts == 1
    assert rig.closed == (1 if mode == 'stream' else 0)


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
@pytest.mark.parametrize('elapsed', [1.0, 1.25])
def test_preflight_reaching_deadline_does_not_enter_sdk(rig, mode, elapsed):
    rig.elapsed = elapsed
    with pytest.raises(RuntimeLimit) as error: rig.invoke(mode)
    assert_released(rig)
    assert error.value.code == 'LLM_WAIT_TIMEOUT'
    assert rig.preflights == 1
    assert rig.calls == [], 'SDK must not start after transport checkpoint exhausted the operation budget'
    assert rig.context.budget.model_calls == 1
    assert rig.context.budget.llm_transport_attempts == 0
    assert rig.closed == 0


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
@pytest.mark.parametrize('fault', ['cancel', 'run', 'journal'])
def test_preflight_control_errors_keep_priority(rig, mode, fault):
    rig.elapsed, rig.fault = (.25 if fault == 'journal' else 1.25), fault
    expected = {'cancel':JobCancelled, 'run':RuntimeLimit, 'journal':RunJournalUnavailable}[fault]
    with pytest.raises(expected) as error: rig.invoke(mode)
    assert_released(rig)
    if fault == 'run': assert error.value.code == 'RUN_DEADLINE'
    assert rig.preflights == 1 and not rig.calls
    assert rig.context.budget.model_calls == 1 and rig.context.budget.llm_transport_attempts == 0


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
def test_legal_native_exception_preserves_identity(rig, mode):
    rig.elapsed, rig.native_error = .25, TimeoutError('synthetic native timeout')
    with pytest.raises(TimeoutError) as error: rig.invoke(mode)
    assert_released(rig)
    assert error.value is rig.native_error
    assert rig.calls == [pytest.approx(.75)]
    assert rig.context.budget.llm_transport_attempts == 1


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
def test_no_run_entry_stays_direct(mode):
    calls = []
    def native(timeout): calls.append(timeout); return 'answer'
    async def async_native(timeout): return native(timeout)
    if mode == 'sync': result = waiting.sync_llm_operation(native, 2)
    elif mode == 'async': result = asyncio.run(asynchronous.async_llm_operation(async_native, 2))
    else: result = ''.join(streaming.open_sdk_stream(lambda timeout:iter([native(timeout)]), 2))
    assert result == 'answer' and calls == [2]


def test_legacy_transport_and_http_contract_remain():
    context = RunContext('synthetic-legacy77', budget=RunBudget(timeout_seconds=10, clock=lambda:0))
    with transport.llm_transport_attempt(2) as value: assert value == 2
    with activate_run(context):
        with transport.llm_transport_attempt(2) as value: assert value == 2
        with transport.provider_attempt(2) as value: assert value == 2
    assert context.budget.llm_transport_attempts == context.budget.provider_attempts == 1


@pytest.mark.parametrize('deadline', [float('nan'), float('inf'), -float('inf')])
def test_nonfinite_internal_deadline_rejected(rig, deadline):
    with activate_run(rig.context):
        with pytest.raises(ValueError):
            with transport.llm_transport_attempt(1, deadline=deadline, clock=lambda:0):
                pytest.fail('invalid internal deadline entered SDK boundary')
    assert rig.context.budget.llm_transport_attempts == 0


def test_deadline_requires_run_and_same_clock(rig):
    with pytest.raises(RunScopeError):
        with transport.llm_transport_attempt(1, deadline=1, clock=lambda:0): pass
    with activate_run(rig.context):
        with pytest.raises(ValueError):
            with transport.llm_transport_attempt(1, deadline=1): pass
    assert rig.context.budget.llm_transport_attempts == 0


def test_transport_does_not_replace_observed_journal_error_with_timeout(rig):
    rig.elapsed, rig.fault = 1.25, 'journal'
    with activate_run(rig.context):
        with pytest.raises(RunJournalUnavailable) as error:
            with transport.llm_transport_attempt(1, deadline=1, clock=lambda:rig.clock[0]):
                pytest.fail('journal failure entered SDK boundary')
    assert rig.preflights == 1 and rig.clock[0] == 1.25
    assert error.value is rig.journal_error
    assert rig.context.budget.llm_transport_attempts == 0


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
def test_journal_and_wait_timeout_race_never_enters_sdk(rig, mode):
    rig.elapsed, rig.fault = 1.25, 'journal'
    with pytest.raises((RunJournalUnavailable, RuntimeLimit)) as error: rig.invoke(mode)
    assert_released(rig)
    if isinstance(error.value, RuntimeLimit): assert error.value.code == 'LLM_WAIT_TIMEOUT'
    else: assert error.value is rig.journal_error
    assert rig.preflights == 1 and rig.calls == []
    assert rig.context.budget.model_calls == 1 and rig.context.budget.llm_transport_attempts == 0
