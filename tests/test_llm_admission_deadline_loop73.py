"""Deterministic scheduled-worker deadlines using only synthetic native calls.

Every pool is real and owned by its fixture. Only llm_wait's clock is replaced;
Run time and thread/Event timeouts remain separate from the operation deadline.
"""
from threading import Event, Thread, current_thread
from types import SimpleNamespace

import pytest

import agent.llm_wait as waiting
from agent.model_admission import native_model_call
from agent.run_context import RunContext, activate_run, current_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled


@pytest.fixture
def clock(monkeypatch):
    value = [0.0]
    monkeypatch.setattr(waiting, 'time', SimpleNamespace(monotonic=lambda: value[0]))
    return value


@pytest.fixture
def pool(monkeypatch):
    value = waiting.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(waiting, '_runtime', value)
    yield value
    value.shutdown(wait=True)


class ScheduledCall:
    """Park the caller either before wait starts or after its first checkpoint."""

    def __init__(self, monkeypatch, pool, clock, *, stage='after_deadline', native=None,
                 context=None, store=None):
        self.pool, self.clock = pool, clock
        self.run_clock = [0.0]
        self.context = context or RunContext(
            'synthetic-73', 'chat-73',
            budget=RunBudget(timeout_seconds=120, clock=lambda: self.run_clock[0]))
        self.store = store
        self.pause, self.resume = Event(), Event()
        self.worker_start, self.worker_entered = Event(), Event()
        self.finished = Event()
        self.calls, self.results, self.errors, self.futures = [], [], [], []
        self.native = native
        self.paused_once = False
        self.thread = Thread(target=self._request, name='synthetic-loop73-caller')
        checkpoint, submit = self.context.checkpoint, pool._pool.submit

        def park():
            self.pause.set()
            if not self.resume.wait(5):
                raise AssertionError('test did not release caller')

        def paused_checkpoint():
            if (stage == 'after_deadline' and current_thread() is self.thread
                    and self.futures and not self.paused_once):
                self.paused_once = True
                park()
            return checkpoint()

        def delayed_submit(function, *args, **kwargs):
            def delayed():
                self.worker_entered.set()
                if not self.worker_start.wait(5):
                    raise AssertionError('test did not release worker')
                return function(*args, **kwargs)
            future = submit(delayed)
            self.futures.append(future)
            if stage == 'before_wait':
                park()
            return future

        monkeypatch.setattr(self.context, 'checkpoint', paused_checkpoint)
        monkeypatch.setattr(pool._pool, 'submit', delayed_submit)

    def _call(self, timeout):
        self.calls.append({'timeout': timeout, 'at': self.clock[0],
                           'context': current_run()})
        if self.native is not None:
            return self.native(timeout)
        return 'synthetic result'

    def _request(self):
        try:
            with activate_run(self.context):
                if self.store is not None:
                    from agent.run_context import bind_run_journal
                    bind_run_journal(self.store)
                with native_model_call():
                    self.results.append(waiting.sync_llm_operation(self._call, 1.0))
        except BaseException as error:
            self.errors.append(error)
        finally:
            self.finished.set()

    def start(self):
        self.thread.start()
        assert self.pause.wait(3), 'caller did not reach scheduled boundary'
        assert self.worker_entered.wait(3), 'real worker did not enter its gate'
        assert self.context.status == 'running'
        assert self.context.budget.summary()['llm_in_flight'] == 1
        return self

    def finish_worker_first(self):
        self.worker_start.set()
        return self.futures[0].exception(timeout=3)

    def finish_caller(self):
        self.resume.set()
        assert self.finished.wait(3), 'caller did not finish'
        self.thread.join(3)
        assert not self.thread.is_alive()

    def close(self):
        self.worker_start.set()
        self.resume.set()
        if self.thread.ident is not None:
            self.thread.join(5)
            assert not self.thread.is_alive(), 'test left its caller running'
        self.pool.shutdown(wait=True)


@pytest.fixture
def scheduled(monkeypatch, pool, clock):
    created = []

    def create(**kwargs):
        value = ScheduledCall(monkeypatch, pool, clock, **kwargs)
        created.append(value)
        return value

    yield create
    for value in reversed(created):
        value.close()


@pytest.mark.parametrize('stage', ['after_deadline', 'before_wait'])
@pytest.mark.parametrize('elapsed', [1.0, 1.25])
def test_late_worker_cannot_start_after_same_wait_deadline(scheduled, clock, stage, elapsed):
    value = scheduled(stage=stage).start()
    clock[0] = elapsed
    worker_error = value.finish_worker_first()
    assert value.calls == [], 'expired operation entered its native provider call'
    assert isinstance(worker_error, RuntimeLimit) and worker_error.code == 'LLM_WAIT_TIMEOUT'
    assert value.context.status == 'running', 'worker must not finalize the owner Run'
    value.finish_caller()
    value.pool.shutdown(wait=True)
    assert not value.results
    assert len(value.errors) == 1 and value.errors[0].code == 'LLM_WAIT_TIMEOUT'
    summary = value.context.budget.summary()
    assert summary['model_calls'] == 1, 'logical reservations are not refunded'
    assert summary['llm_transport_attempts'] == summary['llm_in_flight'] == 0
    assert summary['deadline_exceeded'] is False, 'the whole Run still had time'


@pytest.mark.parametrize('stage', ['after_deadline', 'before_wait'])
def test_legal_queue_time_reduces_native_timeout(scheduled, clock, stage):
    value = scheduled(stage=stage).start()
    clock[0] = .25
    assert value.finish_worker_first() is None
    value.finish_caller()
    value.pool.shutdown(wait=True)
    assert value.results == ['synthetic result'] and not value.errors
    assert len(value.calls) == 1
    assert value.calls[0]['timeout'] == pytest.approx(.75)
    assert value.calls[0]['context'] is value.context
    assert value.context.status == 'done'
    summary = value.context.budget.summary()
    assert summary['model_calls'] == summary['llm_transport_attempts'] == 1
    assert summary['llm_in_flight'] == 0 and 'stop_code' not in summary


@pytest.mark.parametrize('outcome', ['value', 'error', 'native_timeout'])
def test_immediate_native_outcome_and_identity_are_preserved(pool, clock, outcome):
    context = RunContext('synthetic-immediate', budget=RunBudget(clock=lambda: 0.0))
    returned = object()
    failure = TimeoutError('synthetic native timeout') if outcome == 'native_timeout' else ValueError('synthetic error')
    seen = []

    def native(timeout):
        seen.append((current_run(), timeout))
        if outcome != 'value':
            raise failure
        return returned

    with activate_run(context):
        if outcome == 'value':
            with native_model_call():
                assert waiting.sync_llm_operation(native, 1.0) is returned
        else:
            with pytest.raises(type(failure)) as observed:
                with native_model_call():
                    waiting.sync_llm_operation(native, 1.0)
            assert observed.value is failure
    pool.shutdown(wait=True)
    assert seen == [(context, 1.0)]
    summary = context.budget.summary()
    assert summary['model_calls'] == summary['llm_transport_attempts'] == 1
    assert summary['llm_in_flight'] == 0 and 'stop_code' not in summary


@pytest.mark.parametrize('stop', ['local_cancel', 'durable_cancel', 'run_deadline', 'journal_error'])
def test_worker_observes_run_stop_before_own_wait_timeout(scheduled, clock, tmp_path, stop):
    from agent.run_journal import RunJournalUnavailable
    store = None
    if stop == 'durable_cancel':
        from agent.routing.demand import DialogueStateStore
        store = DialogueStateStore(tmp_path / 'synthetic-loop73.db')
    value = scheduled(store=store).start()
    clock[0] = 2.0
    if stop == 'local_cancel':
        value.context.cancel_event.set()
    elif stop == 'durable_cancel':
        from agent.run_cancellation import request_run_cancel
        request_run_cancel(store.path, value.context.user_id, value.context.conversation_id, value.context.run_id)
        assert not value.context.cancel_event.is_set(), 'worker must discover durable cancellation'
    elif stop == 'run_deadline':
        value.run_clock[0] = value.context.budget.timeout_seconds
    else:
        value.context.journal_incomplete = True
    worker_error = value.finish_worker_first()
    assert not value.calls and value.context.status == 'running'
    expected = (JobCancelled if stop.endswith('cancel') else
                RuntimeLimit if stop == 'run_deadline' else RunJournalUnavailable)
    assert isinstance(worker_error, expected)
    if stop == 'run_deadline':
        assert worker_error.code == 'RUN_DEADLINE'
    value.finish_caller()
    value.pool.shutdown(wait=True)
    assert not value.results and len(value.errors) == 1
    assert isinstance(value.errors[0], expected)
    summary = value.context.budget.summary()
    assert summary['llm_transport_attempts'] == summary['llm_in_flight'] == 0
    assert summary['model_calls'] == 1
    assert summary.get('stop_code') != 'LLM_WAIT_TIMEOUT'


def test_waiter_timeout_prevents_delayed_worker_and_keeps_slot_until_exit(scheduled, clock):
    value = scheduled().start()
    clock[0] = 2.0
    value.finish_caller()
    assert len(value.errors) == 1 and value.errors[0].code == 'LLM_WAIT_TIMEOUT'
    assert value.errors[0].may_still_run is True
    assert not value.calls and value.context.budget.summary()['llm_in_flight'] == 1
    worker_error = value.finish_worker_first()
    assert isinstance(worker_error, RuntimeLimit) and worker_error.code == 'LLM_WAIT_TIMEOUT'
    value.pool.shutdown(wait=True)
    assert not value.calls and value.context.budget.summary()['llm_in_flight'] == 0
    assert value.context.budget.llm_transport_attempts == 0


def test_already_started_native_call_keeps_capacity_after_waiter_stops(scheduled, clock):
    native_entered, native_release = Event(), Event()

    def native(timeout):
        native_entered.set()
        if not native_release.wait(5):
            raise AssertionError('test did not release synthetic native call')
        return 'late native result'

    value = scheduled(native=native).start()
    try:
        value.worker_start.set()
        assert native_entered.wait(3)
        clock[0] = 2.0
        value.finish_caller()
        assert not value.results and value.errors[0].code == 'LLM_WAIT_TIMEOUT'
        assert value.context.budget.summary()['llm_in_flight'] == 1
        second = RunContext('synthetic-capacity', budget=RunBudget(clock=lambda: 0.0))
        with pytest.raises(RuntimeLimit) as busy, activate_run(second):
            with native_model_call():
                waiting.sync_llm_operation(lambda _: pytest.fail('occupied capacity reused'), 1.0)
        assert busy.value.code == 'LLM_CAPACITY'
        assert second.budget.llm_transport_attempts == 0
        assert second.budget.summary()['llm_in_flight'] == 0
    finally:
        native_release.set()
    value.pool.shutdown(wait=True)
    assert len(value.calls) == 1
    assert value.context.budget.llm_transport_attempts == 1
    assert value.context.budget.summary()['llm_in_flight'] == 0


def test_unbound_native_call_keeps_direct_legacy_path(monkeypatch, pool, clock):
    assert current_run() is None
    monkeypatch.setattr(pool, 'execute', lambda *args, **kwargs: pytest.fail('unbound call used Run pool'))
    clock[0] = 999.0
    seen = []
    returned = object()

    def native(timeout):
        seen.append((current_run(), timeout))
        return returned

    with native_model_call():
        assert waiting.sync_llm_operation(native, 1.0) is returned
    assert seen == [(None, 1.0)]


def test_stream_pulls_keep_per_wait_budget_past_open_timeout(pool, clock, monkeypatch):
    from agent.llm_stream import open_sdk_stream
    monkeypatch.setattr('agent.llm_stream.time', SimpleNamespace(monotonic=lambda: clock[0]))
    context = RunContext('synthetic-stream', budget=RunBudget(clock=lambda: 0.0))
    closed, opened = [], []

    class SyntheticStream:
        def __init__(self):
            self.values = iter(['first', 'second'])

        def __iter__(self):
            return self

        def __next__(self):
            return next(self.values)

        def close(self):
            closed.append(True)

    def create(timeout):
        opened.append(timeout)
        return SyntheticStream()

    with activate_run(context), native_model_call():
        stream = open_sdk_stream(create, 1.0)
        try:
            clock[0] = 2.0
            assert next(stream) == 'first'
            clock[0] = 4.0
            assert next(stream) == 'second'
            with pytest.raises(StopIteration):
                next(stream)
        finally:
            stream.close()
    pool.shutdown(wait=True)
    assert opened == [1.0] and closed == [True]
    summary = context.budget.summary()
    assert summary['llm_streams_in_flight'] == 0
    assert summary['model_calls'] == summary['llm_transport_attempts'] == 1
    assert 'stop_code' not in summary


def test_submit_failure_preserves_error_and_returns_slot(monkeypatch, pool, clock):
    failure = OSError('synthetic submit failure')
    first = RunContext('synthetic-submit-failure', budget=RunBudget(clock=lambda: 0.0))

    def broken(*args, **kwargs):
        raise failure

    with monkeypatch.context() as patch:
        patch.setattr(pool._pool, 'submit', broken)
        with activate_run(first), native_model_call():
            with pytest.raises(OSError) as observed:
                waiting.sync_llm_operation(lambda _: pytest.fail('failed submit entered native'), 1.0)
        assert observed.value is failure
    assert first.budget.summary()['llm_in_flight'] == 0
    assert first.budget.llm_transport_attempts == 0 and first.budget.model_calls == 1
    second = RunContext('synthetic-submit-recovered', budget=RunBudget(clock=lambda: 0.0))
    with activate_run(second), native_model_call():
        assert waiting.sync_llm_operation(lambda _: 'capacity recovered', 1.0) == 'capacity recovered'
    pool.shutdown(wait=True)
    assert second.budget.summary()['llm_in_flight'] == 0
    assert second.budget.llm_transport_attempts == second.budget.model_calls == 1
