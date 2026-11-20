"""Scheduled real workers with synthetic SDKs; no external provider requests."""
from threading import Event, Thread
from types import SimpleNamespace

import pytest

import agent.llm_stream as streaming
import agent.llm_wait as waiting
from agent.model_admission import native_model_call
from agent.run_context import RunContext, activate_run
from agent.run_journal import RunJournalUnavailable
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled


@pytest.fixture
def clock(monkeypatch):
    value = [0.0]
    fake = SimpleNamespace(monotonic=lambda: value[0])
    monkeypatch.setattr(streaming, 'time', fake, raising=False)
    monkeypatch.setattr(waiting, 'time', fake)
    return value


@pytest.fixture
def pool(monkeypatch):
    result = waiting.BoundedLLMRuntime(max_workers=1)
    monkeypatch.setattr(waiting, '_runtime', result)
    yield result
    result.shutdown(wait=True)


class QueuedOpen:
    def __init__(self, monkeypatch, pool, clock, *, error=None, after_open=None):
        self.clock, self.pool = clock, pool
        self.run_clock = [0.0]
        self.context = RunContext('synthetic-76', budget=RunBudget(timeout_seconds=10, clock=lambda:self.run_clock[0]))
        self.paused, self.resume, self.worker_start, self.open_reply, self.done = (Event() for _ in range(5))
        self.calls, self.errors, self.parts, self.futures = [], [], [], []
        self.closed = 0
        self.error, self.after_open = error, after_open
        self.reply_kinds = []
        self.thread = Thread(target=self.request, name='loop76-synthetic-caller')
        submit = pool._pool.submit
        send = streaming.BoundedSDKStream._send

        def scheduled_submit(function, *args, **kwargs):
            def delayed():
                assert self.worker_start.wait(4), 'worker was not released'
                return function(*args, **kwargs)
            future = submit(delayed)
            self.futures.append(future)
            self.paused.set()
            assert self.resume.wait(4), 'caller was not resumed'
            return future

        def observed_send(bound, kind, value=None):
            send(bound, kind, value)
            if kind in ('opened', 'error'):
                self.reply_kinds.append(kind)
                self.open_reply.set()

        monkeypatch.setattr(pool._pool, 'submit', scheduled_submit)
        monkeypatch.setattr(streaming.BoundedSDKStream, '_send', observed_send)

    def create(self, timeout):
        self.calls.append(timeout)
        if self.error is not None:
            raise self.error
        owner = self
        class Raw:
            def __init__(self):self.values = iter(['one', 'two'])
            def __iter__(self):return self
            def __next__(self):return next(self.values)
            def close(self):owner.closed += 1
        return Raw()

    def request(self):
        try:
            with activate_run(self.context), native_model_call():
                bound = streaming.open_sdk_stream(self.create, 1.0)
                try:
                    if self.after_open is not None:self.after_open()
                    self.parts.extend(bound)
                finally:
                    bound.close()
        except BaseException as error:
            self.errors.append(error)
        finally:
            self.done.set()

    def start(self):
        self.thread.start()
        assert self.paused.wait(2)
        assert self.context.budget.llm_streams_in_flight == 1
        return self

    def open_worker(self):
        self.worker_start.set()
        assert self.open_reply.wait(2), 'worker never produced an open outcome'

    def finish(self):
        self.resume.set()
        assert self.done.wait(2), 'caller did not complete'
        self.thread.join(2)

    def cleanup(self):
        # Finite teardown even on the old source's restarted virtual deadline.
        self.clock[0] += 20
        self.worker_start.set()
        self.resume.set()
        if self.thread.ident is not None:
            self.thread.join(4)
            assert not self.thread.is_alive(), 'test leaked caller'


@pytest.fixture
def queued(monkeypatch, pool, clock):
    created = []
    def make(**kwargs):
        result = QueuedOpen(monkeypatch,pool,clock,**kwargs)
        created.append(result)
        return result
    yield make
    for result in reversed(created):result.cleanup()


@pytest.mark.parametrize('elapsed', [1.0, 1.25])
def test_expired_queued_open_never_enters_sdk(queued, clock, elapsed):
    value = queued().start()
    clock[0] = elapsed
    value.open_worker()
    assert value.calls == [], 'late worker created an SDK stream'
    assert value.reply_kinds == ['error']
    value.finish()
    assert len(value.errors) == 1 and value.errors[0].code == 'LLM_WAIT_TIMEOUT'
    assert not value.parts and value.closed == 0
    assert value.context.budget.model_calls == 1
    assert value.context.budget.llm_transport_attempts == 0
    assert value.futures[0].done() and value.context.budget.llm_streams_in_flight == 0


def test_legal_queue_time_reduces_sdk_timeout(queued, clock):
    value = queued().start()
    clock[0] = .25
    value.open_worker()
    value.finish()
    assert not value.errors and value.parts == ['one','two']
    assert value.calls == [pytest.approx(.75)] and value.closed == 1
    assert value.context.status == 'done'
    assert value.context.budget.model_calls == value.context.budget.llm_transport_attempts == 1


def test_open_wait_does_not_restart_deadline_after_submit(queued, clock):
    value = queued().start()
    clock[0] = .25
    value.open_worker()
    clock[0] = 1.25
    value.finish()
    assert not value.parts, 'expired open wait returned content'
    assert len(value.errors) == 1 and value.errors[0].code == 'LLM_WAIT_TIMEOUT'
    assert value.closed == 1 and value.calls == [pytest.approx(.75)]


def test_later_pulls_do_not_inherit_open_deadline(queued, clock):
    value = queued(after_open=lambda:clock.__setitem__(0,5.0)).start()
    clock[0] = .25
    value.open_worker()
    value.finish()
    assert value.parts == ['one','two'] and not value.errors and value.closed == 1
    assert value.context.status == 'done'


@pytest.mark.parametrize('reason', ['cancel', 'run_deadline', 'journal'])
def test_run_stop_before_create_keeps_priority(queued, clock, reason):
    value = queued().start()
    clock[0] = 1.25
    if reason == 'cancel':value.context.cancel_event.set()
    elif reason == 'run_deadline':value.run_clock[0] = 11
    else:value.context.journal_incomplete = True
    value.open_worker()
    value.finish()
    assert value.calls == [] and len(value.errors) == 1
    expected = {'cancel':JobCancelled,'run_deadline':RuntimeLimit,'journal':RunJournalUnavailable}[reason]
    assert isinstance(value.errors[0],expected)
    if reason == 'run_deadline':assert value.errors[0].code == 'RUN_DEADLINE'
    assert value.context.budget.llm_transport_attempts == 0


@pytest.mark.parametrize('error_type', [ValueError, TimeoutError, KeyboardInterrupt])
def test_native_create_error_keeps_identity(queued, clock, error_type):
    original = error_type('synthetic create failure')
    value = queued(error=original).start()
    clock[0] = .25
    value.open_worker()
    value.finish()
    assert value.errors == [original] and value.errors[0] is original
    assert value.calls == [pytest.approx(.75)] and not value.parts
    assert value.context.budget.llm_transport_attempts == 1


def test_unbound_open_keeps_native_timeout(clock):
    calls=[]
    raw=object()
    clock[0]=50
    assert streaming.open_sdk_stream(lambda seconds:calls.append(seconds) or raw,1) is raw
    assert calls == [1.0]


def test_submit_failure_releases_stream_capacity(monkeypatch,pool,clock):
    original=OSError('synthetic submit failure')
    def fail(*args,**kwargs):raise original
    monkeypatch.setattr(pool._pool,'submit',fail)
    context=RunContext('synthetic-76-submit')
    with pytest.raises(OSError) as error,activate_run(context):
        streaming.open_sdk_stream(lambda timeout:pytest.fail('SDK must not run'),1)
    assert error.value is original and context.budget.llm_streams_in_flight==0
    assert pool._slots.acquire(blocking=False)
    pool._slots.release()
