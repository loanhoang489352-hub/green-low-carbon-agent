"""EOF is permanent, but SDK cleanup and capacity still follow real exit."""
from asyncio import CancelledError
from contextvars import Context
from threading import Event, Lock, current_thread
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest

from agent.llm_stream import open_sdk_stream
from agent.run_context import RunContext, activate_run
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from tests.test_llm_transport_loop15 import isolated_io
from tests.test_stream_wait_loop18 import owned_pool


class SyntheticStream:
    def __init__(self, values=(), *, close_gate=None, close_error=None, pull_error=None):
        self.values = iter(values)
        self.close_gate, self.close_error, self.pull_error = close_gate, close_error, pull_error
        self.close_entered = Event()
        self.pulls = self.closes = 0

    def __iter__(self):
        return self

    def __next__(self):
        self.pulls += 1
        if self.pull_error is not None:
            raise self.pull_error
        return next(self.values)

    def close(self):
        self.closes += 1
        self.close_entered.set()
        if self.close_gate is not None:
            if not self.close_gate.wait(3):
                raise AssertionError('synthetic cleanup was not released')
        if self.close_error is not None:
            raise self.close_error


def finished(bound):
    assert bound.work.finished.wait(2), 'synthetic worker must really exit'
    assert bound.context.budget.llm_in_flight == 0
    assert bound.context.budget.llm_streams_in_flight == 0


@pytest.mark.parametrize('values', [[], ['one'], ['one', 'two', 'three']])
def test_repeated_eof_and_second_list_never_fail_run(values):
    raw = SyntheticStream(values)
    context = RunContext('loop75-synthetic')
    creates = []
    with activate_run(context):
        bound = open_sdk_stream(lambda timeout: creates.append(timeout) or raw, .1)
        assert list(bound) == values
        finished(bound)
        for _ in range(3):
            with pytest.raises(StopIteration):
                next(bound)
        assert list(bound) == []
        context.checkpoint()
        bound.close()
        bound.close()
    assert context.status == 'done'
    assert raw.pulls == len(values) + 1 and raw.closes == len(creates) == 1
    assert context.budget.llm_transport_attempts == 1


def test_eof_remains_readable_after_owner_run_finishes():
    raw = SyntheticStream()
    context = RunContext('loop75-synthetic')
    with activate_run(context):
        bound = open_sdk_stream(lambda timeout: raw, .1)
        with pytest.raises(StopIteration):
            next(bound)
        finished(bound)
    for _ in range(3):
        with pytest.raises(StopIteration):
            next(bound)
    bound.close()
    assert context.status == 'done' and raw.pulls == raw.closes == 1


@pytest.mark.parametrize('reason', ['cancel', 'deadline'])
def test_eof_does_not_mutate_stop_but_run_checkpoint_still_rejects(reason):
    clock = [0.0]
    context = RunContext('loop75-synthetic', budget=RunBudget(timeout_seconds=10, clock=lambda: clock[0]))
    raw = SyntheticStream()
    expected = JobCancelled if reason == 'cancel' else RuntimeLimit
    checkpoint_observed = False
    with pytest.raises(expected) as stopped:
        with activate_run(context):
            bound = open_sdk_stream(lambda timeout: raw, .1)
            with pytest.raises(StopIteration):
                next(bound)
            finished(bound)
            if reason == 'cancel':
                context.cancel_event.set()
            else:
                clock[0] = 11.0
            for _ in range(3):
                with pytest.raises(StopIteration):
                    next(bound)
            with pytest.raises(expected) as checked:
                context.checkpoint()
            if reason == 'deadline':
                assert checked.value.code == 'RUN_DEADLINE'
            checkpoint_observed = True
            bound.close()
    assert checkpoint_observed, 'must reach the explicit checkpoint after repeated EOF'
    if reason == 'deadline':
        assert stopped.value.code == 'RUN_DEADLINE'
    assert context.status == ('cancelled' if reason == 'cancel' else 'failed')
    assert raw.pulls == raw.closes == 1


@pytest.mark.parametrize('cleanup', ['normal', 'soft_error', 'control_error'])
def test_eof_keeps_cleanup_capacity_and_close_exception_contract(cleanup):
    release = Event()
    failure = {'normal': None, 'soft_error': ValueError('synthetic cleanup'),
               'control_error': CancelledError('synthetic control')}[cleanup]
    raw = SyntheticStream(close_gate=release, close_error=failure)
    context = RunContext('loop75-synthetic')
    try:
        with activate_run(context):
            bound = open_sdk_stream(lambda timeout: raw, .1)
            with pytest.raises(StopIteration):
                next(bound)
            assert raw.close_entered.wait(1)
            for _ in range(3):
                with pytest.raises(StopIteration):
                    next(bound)
            assert context.budget.llm_streams_in_flight == 1
            assert context.budget.llm_in_flight == 0  # Sync operations are a separate resource kind.
            assert not bound.work.finished.is_set()
            other = RunContext('loop75-other')
            forbidden_calls = []
            def capacity_check():
                with pytest.raises(RuntimeLimit) as error, activate_run(other):
                    open_sdk_stream(lambda timeout: forbidden_calls.append(timeout), .1)
                assert error.value.code == 'LLM_CAPACITY'
            Context().run(capacity_check)
            assert forbidden_calls == [] and other.budget.llm_transport_attempts == 0
            release.set()
            finished(bound)
            if cleanup == 'control_error':
                with pytest.raises(CancelledError) as error:
                    bound.close()
                assert error.value is failure
            else:
                bound.close()
            bound.close()
        recovered = RunContext('loop75-recovered')
        with activate_run(recovered):
            replacement = open_sdk_stream(lambda timeout: SyntheticStream(['healthy']), .5)
            assert list(replacement) == ['healthy']
            replacement.close()
        assert raw.pulls == raw.closes == 1
    finally:
        release.set()


def test_eof_does_not_skip_timeout_of_explicit_close():
    release = Event()
    raw = SyntheticStream(close_gate=release)
    context = RunContext('loop75-synthetic')
    reached_close = False
    try:
        with pytest.raises(RuntimeLimit) as error, activate_run(context):
            bound = open_sdk_stream(lambda timeout: raw, .1)
            with pytest.raises(StopIteration):
                next(bound)
            assert raw.close_entered.wait(1)
            for _ in range(3):
                with pytest.raises(StopIteration):
                    next(bound)
            reached_close = True
            bound.close()
        assert reached_close, 'timeout must originate in explicit close, not repeated EOF'
        assert error.value.code == 'LLM_WAIT_TIMEOUT' and error.value.may_still_run
        assert context.status == 'failed' and context.budget.llm_streams_in_flight == 1
        assert not bound.work.finished.is_set()
    finally:
        release.set()
    finished(bound)
    assert raw.closes == raw.pulls == 1


@pytest.mark.parametrize('error_type', [ValueError, CancelledError])
def test_failure_before_eof_is_preserved_instead_of_silenced(error_type):
    failure = error_type('synthetic pull')
    raw = SyntheticStream(pull_error=failure)
    context = RunContext('loop75-synthetic')
    with activate_run(context):
        bound = open_sdk_stream(lambda timeout: raw, .5)
        with pytest.raises(error_type) as error:
            next(bound)
        assert error.value is failure
        finished(bound)
        with pytest.raises(StopIteration):
            next(bound)
    assert raw.pulls == raw.closes == 1


def test_unbound_stream_is_still_the_original_sdk_object():
    raw = SyntheticStream(['legacy'])
    returned = open_sdk_stream(lambda timeout: raw, .1)
    assert returned is raw and list(returned) == ['legacy']
    returned.close()
    assert raw.closes == 1


def test_eof_without_an_sdk_close_method_is_still_permanent():
    context = RunContext('loop75-synthetic')
    with activate_run(context):
        bound = open_sdk_stream(lambda timeout: iter(['no-close']), .1)
        assert list(bound) == ['no-close']
        finished(bound)
        for _ in range(3):
            with pytest.raises(StopIteration):
                next(bound)
        bound.close()
    assert context.status == 'done'


@pytest.mark.parametrize('terminal', ['eof', 'close'])
def test_consumer_paused_before_lock_rechecks_terminal_state(terminal):
    entered, resume = Event(), Event()
    lock = Lock()
    class ScheduledLock:
        def acquire(self, blocking=False):
            if current_thread().name.startswith('late-reader'):
                entered.set()
                assert resume.wait(3), 'synthetic reader was not resumed'
            return lock.acquire(blocking=blocking)

        def release(self):
            lock.release()

    def read_end(bound):
        with pytest.raises(StopIteration):
            next(bound)
        return 'end'

    raw = SyntheticStream()
    context = RunContext('loop75-synthetic')
    with activate_run(context):
        bound = open_sdk_stream(lambda timeout: raw, .1)
        bound._pull_lock = ScheduledLock()
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix='late-reader') as executor:
            late = executor.submit(copy_context().run, read_end, bound)
            try:
                assert entered.wait(1)
                if terminal == 'eof':
                    read_end(bound)
                else:
                    bound.close()
                finished(bound)
            finally:
                resume.set()
            assert late.result(timeout=2) == 'end'
        bound.close()
    assert raw.pulls == (1 if terminal == 'eof' else 0) and raw.closes == 1
    assert context.status == 'done'
