"""A slow durable-cancel check must consume the original operation deadline."""
import asyncio
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from agent import llm_async, llm_stream, llm_wait, provider_runtime
from agent.run_context import RunContext, activate_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled


@pytest.fixture
def boundary(monkeypatch):
    clock = [0.0]
    fake_time = SimpleNamespace(monotonic=lambda: clock[0])
    for module in (llm_async, llm_stream, llm_wait, provider_runtime):
        monkeypatch.setattr(module, 'time', fake_time)
    pool = llm_wait.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(llm_wait, '_runtime', pool)
    context = RunContext('synthetic-review', budget=RunBudget(timeout_seconds=10, clock=fake_time.monotonic))
    state = SimpleNamespace(armed=False, delay=0, cancel=False)

    class Journal:
        def check_cancellation(self, *args):
            if state.armed:
                state.armed = False
                clock[0] += state.delay
                if state.cancel:
                    raise JobCancelled()

        def finish(self, *args, **kwargs):
            pass

    context.journal = Journal()
    original = provider_runtime.llm_transport_attempt

    @contextmanager
    def slow_boundary(*args, **kwargs):
        state.armed = True
        with original(*args, **kwargs) as timeout:
            yield timeout

    for module in (llm_async, llm_stream, llm_wait):
        monkeypatch.setattr(module, 'llm_transport_attempt', slow_boundary)
    yield context, state
    pool.shutdown(wait=True)


def invoke(mode, calls):
    def sdk(timeout):
        calls.append(timeout)
        return iter(()) if mode == 'stream' else 'answer'

    if mode == 'sync':
        return llm_wait.sync_llm_operation(sdk, 1)
    if mode == 'stream':
        stream = llm_stream.open_sdk_stream(sdk, 1)
        assert list(stream) == []
        stream.close()
        return 'answer'

    async def request():
        async def async_sdk(timeout):
            return sdk(timeout)
        try:
            return await llm_async.async_llm_operation(async_sdk, 1)
        finally:
            for _ in range(30):
                if not llm_async._pending_tasks:
                    break
                await asyncio.sleep(0)
            assert not llm_async._pending_tasks
    return asyncio.run(request())


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
@pytest.mark.parametrize('delay', [1.0, 1.25])
def test_expired_during_cancel_check_never_starts_sdk(boundary, mode, delay):
    context, state = boundary
    state.delay = delay
    calls = []
    with pytest.raises(RuntimeLimit) as stopped:
        with activate_run(context):
            invoke(mode, calls)
    assert stopped.value.code == 'LLM_WAIT_TIMEOUT'
    assert calls == []
    assert context.budget.llm_in_flight == 0
    assert context.budget.llm_streams_in_flight == 0
    assert context.budget.llm_async_in_flight == 0


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
def test_cancel_check_latency_is_subtracted_from_native_timeout(boundary, mode):
    context, state = boundary
    state.delay = .25
    calls = []
    with activate_run(context):
        assert invoke(mode, calls) == 'answer'
    assert calls == [.75]


@pytest.mark.parametrize('mode', ['sync', 'async', 'stream'])
def test_cancellation_keeps_precedence_over_local_deadline(boundary, mode):
    context, state = boundary
    state.delay, state.cancel = 1.25, True
    calls = []
    with pytest.raises(JobCancelled):
        with activate_run(context):
            invoke(mode, calls)
    assert calls == []


def test_no_run_transport_contract_is_unchanged():
    with provider_runtime.llm_transport_attempt(2) as timeout:
        assert timeout == 2
