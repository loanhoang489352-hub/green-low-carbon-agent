"""Stop a real scheduled worker before it enters a synthetic business function."""
from threading import Event, Thread, current_thread

import pytest

from agent.run_context import RunContext, activate_run, bind_run_journal, current_run
from agent.run_cancellation import request_run_cancel
from agent.run_journal import RunJournalUnavailable
from agent.routing.demand import DialogueStateStore
from agent.tool_runtime import BoundedToolRuntime, RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from agent.tools.base import BaseTool, ToolResult
from agent.tools.registry import ToolRegistry
from agent import tool_dispatcher


@pytest.fixture
def pool():
    runtime = BoundedToolRuntime(max_workers=1)
    yield runtime
    runtime.shutdown(wait=True)


@pytest.mark.parametrize('entry', ['runtime', 'dispatcher'])
@pytest.mark.parametrize('stop', ['local_cancel', 'durable_cancel', 'deadline', 'wait_timeout'])
def test_stopped_request_never_enters_delayed_business_call(tmp_path, monkeypatch, pool, entry, stop):
    entered, release, caller_finished, drained = Event(), Event(), Event(), Event()
    calls, errors, results, futures = [], [], [], []
    clock = [0.0]
    context = RunContext('synthetic-71', 'chat-71', budget=RunBudget(clock=lambda: clock[0]))
    store = DialogueStateStore(tmp_path / 'tasks.db')
    submit = pool._pool.submit

    def delayed_submit(function, *args, **kwargs):
        def delayed():
            entered.set()
            assert release.wait(5), 'test did not release worker'
            return function(*args, **kwargs)
        future = submit(delayed)
        futures.append(future)
        return future

    class SyntheticTool(BaseTool):
        name = 'synthetic_write'
        description = 'Synthetic effect counter'
        parameters = []

        def execute(self, **kwargs):
            calls.append(current_run().run_id)
            return ToolResult(True, data={'text': 'synthetic effect'})

    tool = SyntheticTool()
    registry = ToolRegistry()
    registry.register(tool)
    monkeypatch.setattr('agent.tools.get_registry', lambda: registry)
    monkeypatch.setattr(tool_dispatcher, 'get_tool_runtime', lambda: pool)
    monkeypatch.setattr(pool._pool, 'submit', delayed_submit)
    timeout = .05 if stop == 'wait_timeout' else 3

    def caller():
        try:
            with activate_run(context):
                bind_run_journal(store)
                if entry == 'dispatcher':
                    results.append(tool_dispatcher.dispatch_tool_call(tool.name, '{}', timeout_seconds=timeout))
                else:
                    results.append(pool.execute(tool.execute, timeout))
        except BaseException as error:
            errors.append(error)
        finally:
            caller_finished.set()

    thread = Thread(target=caller)
    thread.start()
    try:
        assert entered.wait(3)
        assert context.budget.summary()['tool_in_flight'] == 1
        if stop == 'local_cancel':
            context.cancel_event.set()
        elif stop == 'durable_cancel':
            request_run_cancel(store.path, context.user_id, context.conversation_id, context.run_id)
        elif stop == 'deadline':
            clock[0] = context.budget.timeout_seconds + 1
        assert caller_finished.wait(3), 'caller did not observe stopping'
        if stop.endswith('cancel'):
            assert len(errors) == 1 and isinstance(errors[0], JobCancelled)
        elif stop == 'wait_timeout' and entry == 'dispatcher':
            assert not errors and results[0]['code'] == 'TOOL_TIMEOUT'
        else:
            assert len(errors) == 1 and isinstance(errors[0], RuntimeLimit)
        saved = context.journal.get(context.user_id, context.conversation_id, context.run_id)
        assert saved['budget']['tool_in_flight'] == 1
        assert context.budget.summary()['tool_in_flight'] == 1
        with pytest.raises(RuntimeLimit) as busy:
            pool.execute(lambda: pytest.fail('resource released before future exit'), 1)
        assert busy.value.code == 'TOOL_CAPACITY'
        assert not calls
        futures[0].add_done_callback(lambda future: drained.set())
        release.set()
        assert drained.wait(3)
        assert not calls, 'stopped request started a late business side effect'
        assert context.budget.summary()['tool_in_flight'] == 0
        assert context.journal.get(context.user_id, context.conversation_id, context.run_id) == saved
        with activate_run(RunContext('synthetic-next', 'next')):
            assert pool.execute(lambda: 'capacity returned', 1) == 'capacity returned'
    finally:
        release.set()
        thread.join(5)
        assert not thread.is_alive()


@pytest.mark.parametrize('bound', [False, True])
@pytest.mark.parametrize('outcome', ['success', 'error'])
def test_active_or_unbound_worker_keeps_outcome_and_context(pool, bound, outcome):
    context = RunContext('synthetic-71') if bound else None
    observed = []
    error = ValueError('synthetic business failure')

    def call():
        observed.append(current_run())
        if outcome == 'error':
            raise error
        return 'done'

    def check():
        if outcome == 'error':
            with pytest.raises(ValueError) as result:
                pool.execute(call, 1)
            assert result.value is error
        else:
            assert pool.execute(call, 1) == 'done'

    if bound:
        with activate_run(context):
            check()
    else:
        check()
    pool.shutdown(wait=True)
    assert observed == [context]
    if bound:
        assert context.budget.summary()['tool_in_flight'] == 0


def test_timed_out_tool_cannot_start_while_owner_continues(pool, monkeypatch):
    release = Event()
    calls, futures = [], []
    submit = pool._pool.submit

    def gate(function, *args):
        def delayed():
            assert release.wait(5)
            return function(*args)
        future = submit(delayed)
        futures.append(future)
        return future

    monkeypatch.setattr(pool._pool, 'submit', gate)
    context = RunContext('synthetic-owner-continues')
    try:
        with activate_run(context):
            with pytest.raises(RuntimeLimit) as timeout:
                pool.execute(lambda: calls.append('late'), .05)
            assert timeout.value.code == 'TOOL_TIMEOUT'
            assert context.status == 'running'
            drained = Event()
            futures[0].add_done_callback(lambda _: drained.set())
            release.set()
            assert drained.wait(3)
            assert calls == []
            assert context.budget.summary()['tool_in_flight'] == 0
            assert pool.execute(lambda: 'next tool', 1) == 'next tool'
        assert context.status == 'done'
    finally:
        release.set()


@pytest.mark.parametrize('stop,expected', [('local', JobCancelled), ('durable', JobCancelled),
                                           ('deadline', RuntimeLimit), ('journal', RunJournalUnavailable)])
def test_worker_observes_stop_before_waiter(tmp_path, monkeypatch, pool, stop, expected):
    waiting, resume_caller, start_worker = Event(), Event(), Event()
    calls, futures, caller_errors = [], [], []
    clock = [0.0]
    context = RunContext('synthetic-71', 'worker-first', budget=RunBudget(clock=lambda: clock[0]))
    store = DialogueStateStore(tmp_path / 'tasks.db')
    checkpoint, submit = context.checkpoint, pool._pool.submit

    def park_waiter():
        if current_thread() is caller and futures:
            waiting.set()
            assert resume_caller.wait(5)
        checkpoint()

    def gated_submit(function, *args):
        def delayed():
            assert start_worker.wait(5)
            return function(*args)
        future = submit(delayed)
        futures.append(future)
        return future

    def request():
        try:
            with activate_run(context):
                bind_run_journal(store)
                pool.execute(lambda: calls.append('late'), 3)
        except BaseException as exc:
            caller_errors.append(exc)

    monkeypatch.setattr(context, 'checkpoint', park_waiter)
    monkeypatch.setattr(pool._pool, 'submit', gated_submit)
    caller = Thread(target=request)
    caller.start()
    try:
        assert waiting.wait(3)
        if stop == 'local':
            context.cancel_event.set()
        elif stop == 'durable':
            request_run_cancel(store.path, context.user_id, context.conversation_id, context.run_id)
            assert not context.cancel_event.is_set()
        elif stop == 'deadline':
            clock[0] = context.budget.timeout_seconds
        else:
            context.journal_incomplete = True
        start_worker.set()
        outcome = futures[0].exception(timeout=3)
        assert not calls, 'worker entered business function before waiter observed stop'
        assert isinstance(outcome, expected)
        assert context.status == 'running'
        if stop == 'deadline':
            assert outcome.code == 'RUN_DEADLINE'
    finally:
        start_worker.set()
        resume_caller.set()
        caller.join(5)
    assert not caller.is_alive()
    assert len(caller_errors) == 1 and isinstance(caller_errors[0], expected)
