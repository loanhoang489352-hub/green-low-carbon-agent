"""Real asyncio scheduling with a separate synthetic admission clock."""
import asyncio
from types import SimpleNamespace

import pytest

import agent.llm_async as operation
import agent.llm_wait as waiting
from agent.run_context import RunContext, activate_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled


@pytest.fixture
def setup(monkeypatch):
    clock = [0.0]
    pool = waiting.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(waiting, '_runtime', pool)
    monkeypatch.setattr(operation, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    yield clock, pool
    pool.shutdown(wait=True)


async def drain(context):
    for _ in range(20):
        if context.budget.llm_async_in_flight == 0:
            return
        await asyncio.sleep(0)
    pytest.fail('capacity was not released after task exit')


def schedule_before_child(monkeypatch, clock, when, *, on_start=None):
    create = asyncio.create_task
    def delayed(coro):
        # call_soon is queued before the actual child; no real sleeps or SDK.
        def advance():
            clock[0] = when
            if on_start:
                on_start()
        asyncio.get_running_loop().call_soon(advance)
        return create(coro)
    monkeypatch.setattr(operation.asyncio, 'create_task', delayed)


@pytest.mark.parametrize('when', [1.0, 2.0])
def test_expired_scheduled_child_never_starts_transport(monkeypatch, setup, when):
    clock,pool = setup
    context = RunContext('synthetic-74', budget=RunBudget(timeout_seconds=120,clock=lambda:0.0))
    calls = []
    async def native(timeout):
        calls.append(timeout)
        return 'late'
    async def run():
        schedule_before_child(monkeypatch,clock,when)
        with pytest.raises(RuntimeLimit) as error,activate_run(context):
            await operation.async_llm_operation(native,1)
        await drain(context)
        assert error.value.code == 'LLM_WAIT_TIMEOUT'
        assert calls == [] and context.budget.llm_transport_attempts == 0
    asyncio.run(run())


@pytest.mark.parametrize('result', ['success','value_error','native_timeout'])
def test_queue_time_deducted_and_result_identity_kept(monkeypatch, setup, result):
    clock,pool = setup
    context = RunContext('synthetic-74', budget=RunBudget(timeout_seconds=120,clock=lambda:0.0))
    payload = object()
    exception = ValueError('synthetic') if result=='value_error' else TimeoutError('synthetic')
    calls=[]
    async def native(timeout):
        calls.append(timeout)
        if result!='success':
            raise exception
        return payload
    async def run():
        schedule_before_child(monkeypatch,clock,.25)
        if result=='success':
            with activate_run(context):
                assert await operation.async_llm_operation(native,1) is payload
        else:
            with pytest.raises(type(exception)) as error,activate_run(context):
                await operation.async_llm_operation(native,1)
            assert error.value is exception
        await drain(context)
        assert calls == [.75] and context.budget.llm_transport_attempts == 1
    asyncio.run(run())


@pytest.mark.parametrize('stop',['cancel','run_deadline'])
def test_parent_stop_priority_before_async_admission(monkeypatch, setup, stop):
    clock,pool = setup
    run_clock=[0.0]
    context=RunContext('synthetic-74',budget=RunBudget(timeout_seconds=120,clock=lambda:run_clock[0]))
    calls=[]
    async def native(timeout):calls.append(timeout)
    def stopped():
        if stop=='cancel':context.cancel_event.set()
        else:run_clock[0]=121
    async def run():
        schedule_before_child(monkeypatch,clock,2,on_start=stopped)
        with pytest.raises(JobCancelled if stop=='cancel' else RuntimeLimit) as error,activate_run(context):
            await operation.async_llm_operation(native,1)
        await drain(context)
        if stop=='run_deadline':assert error.value.code=='RUN_DEADLINE'
        assert not calls and context.budget.llm_transport_attempts==0
    asyncio.run(run())


def test_no_run_keeps_original_timeout(setup):
    async def native(timeout):return timeout
    assert asyncio.run(operation.async_llm_operation(native,7))==7


def test_failed_create_task_releases_capacity(monkeypatch, setup):
    clock,pool=setup
    context=RunContext('synthetic-74')
    failure=RuntimeError('synthetic scheduler failure')
    async def native(timeout):pytest.fail('unexpected transport')
    async def run():
        with monkeypatch.context() as patch:
            def fail(coro):raise failure
            patch.setattr(operation.asyncio,'create_task',fail)
            with pytest.raises(RuntimeError) as error,activate_run(context):
                await operation.async_llm_operation(native,1)
            assert error.value is failure
        assert context.budget.llm_async_in_flight==0
        async def healthy(timeout):return 'ok'
        with activate_run(RunContext('synthetic-other')):
            assert await operation.async_llm_operation(healthy,1)=='ok'
    asyncio.run(run())
