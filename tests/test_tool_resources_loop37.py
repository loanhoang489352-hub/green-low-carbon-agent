"""Actual bounded futures, resource counts and immutable terminal snapshots."""
from contextlib import closing
import json
from threading import Event

import pytest

from agent.run_context import RunContext, activate_run
from agent.run_journal import RunJournal
from agent.tool_runtime import BoundedToolRuntime, RunBudget, RuntimeLimit
from tests.test_durable_wait_cancellation_loop36 import execution, cancel, isolated, lease_directory
from tests.test_agent_stage_tasks_loop11 import runtime
from tests.test_trace_profile_jev import jev


@pytest.fixture
def pool():
    value = BoundedToolRuntime(max_workers=1)
    try:
        yield value
    finally:
        value.shutdown(wait=True)


def test_timeout_keeps_actual_resource_until_worker_finishes(pool):
    release, started = Event(), Event()
    budget = RunBudget()
    context = RunContext('synthetic-a', 'chat-a', budget=budget)
    def tool():
        started.set()
        assert release.wait(3)
        return 'private late result'
    try:
        with pytest.raises(RuntimeLimit) as stopped, activate_run(context):
            pool.execute(tool, .03)
        assert started.is_set() and stopped.value.code == 'TOOL_TIMEOUT'
        assert budget.summary().get('tool_in_flight') == 1
        with pytest.raises(RuntimeLimit) as busy:
            pool.execute(lambda: pytest.fail('occupied slot reused'), .2)
        assert busy.value.code == 'TOOL_CAPACITY'
    finally:
        release.set()
        pool.shutdown(wait=True)
    assert budget.summary()['tool_in_flight'] == 0


def test_deadline_truthfully_marks_live_tool_and_freezes_terminal_count(tmp_path, pool):
    started, release = Event(), Event()
    clock = [0.0]
    budget = RunBudget(timeout_seconds=1, clock=lambda: clock[0])
    def tool():
        started.set()
        assert release.wait(3)
        return 'private late result'
    value = execution(tmp_path, lambda context: pool.execute(tool, 2), budget=budget)
    try:
        assert started.wait(2)
        clock[0] = 2
        assert value.finished.wait(.6) and len(value.errors) == 1
        error = value.errors[0]
        assert isinstance(error, RuntimeLimit) and error.code == 'RUN_DEADLINE'
        assert error.may_still_run is True
        saved = RunJournal(value.store).get('synthetic-a', 'chat-a', value.context.run_id)
        assert saved['status'] == 'failed'
        assert saved['budget']['tool_in_flight'] == 1
        assert saved['budget']['tool_count_observed_at'] == 'snapshot_creation'
    finally:
        release.set()
        value.thread.join(3)
        pool.shutdown(wait=True)
    assert budget.summary()['tool_in_flight'] == 0
    assert RunJournal(value.store).get('synthetic-a', 'chat-a', value.context.run_id) == saved


@pytest.mark.parametrize('outcome', ['value', 'error', 'native_timeout', 'base_error'])
def test_real_future_completion_releases_count_without_extra_logical_admission(pool, outcome):
    budget = RunBudget()
    context = RunContext('synthetic-a', 'chat-a', budget=budget)
    observed = []
    def call():
        from agent.run_context import current_run
        assert current_run() is context
        observed.append(budget.summary()['tool_in_flight'])
        if outcome == 'error': raise ValueError('controlled exception')
        if outcome == 'native_timeout': raise TimeoutError('controlled native timeout')
        if outcome == 'base_error': raise KeyboardInterrupt('controlled base exception')
        return 'safe value'
    with activate_run(context):
        budget.before_tool()
        if outcome == 'value': assert pool.execute(call, 1) == 'safe value'
        elif outcome == 'error':
            with pytest.raises(ValueError): pool.execute(call, 1)
        elif outcome == 'base_error':
            with pytest.raises(KeyboardInterrupt): pool.execute(call, 1)
        else:
            with pytest.raises(RuntimeLimit) as error: pool.execute(call, 1)
            assert error.value.code == 'TOOL_TIMEOUT'  # Original native TimeoutError contract.
    pool.shutdown(wait=True)
    summary = budget.summary()
    assert observed == [1] and summary['tool_in_flight'] == 0
    assert summary['tool_calls'] == 1 and summary['model_calls'] == summary['provider_attempts'] == 0
    assert summary['tool_wait_scope'] == 'bound_tool_runtime_futures'


def test_submission_failure_returns_slot_and_count(pool, monkeypatch):
    first = RunContext('synthetic-a')
    with monkeypatch.context() as patch:
        def broken(*args, **kwargs): raise OSError('controlled submit failure')
        patch.setattr(pool._pool, 'submit', broken)
        with pytest.raises(OSError), activate_run(first): pool.execute(lambda: None, .2)
    assert first.budget.summary()['tool_in_flight'] == 0
    second = RunContext('synthetic-b')
    with activate_run(second): assert pool.execute(lambda: 'slot returned', .2) == 'slot returned'
    pool.shutdown(wait=True)
    assert second.budget.summary()['tool_in_flight'] == 0


def test_stop_between_slot_admission_and_registration_returns_slot(pool, monkeypatch):
    from agent.trace import JobCancelled
    context = RunContext('synthetic-a')
    original = pool._slots.acquire
    with monkeypatch.context() as patch:
        def acquire(*args, **kwargs):
            result = original(*args, **kwargs)
            if result: context.cancel_event.set()
            return result
        patch.setattr(pool._slots, 'acquire', acquire)
        with pytest.raises(JobCancelled), activate_run(context):
            pool.execute(lambda: pytest.fail('cancelled before submission'), .2)
    assert context.budget.summary()['tool_in_flight'] == 0
    with activate_run(RunContext('synthetic-b')):
        assert pool.execute(lambda: 'slot returned', .2) == 'slot returned'


@pytest.mark.parametrize('stop', ['durable', 'local'])
def test_cancelled_journal_count_is_historical_not_late_worker_write(tmp_path, pool, stop):
    from agent.trace import JobCancelled
    started, release = Event(), Event()
    def tool(): started.set(); assert release.wait(3); return 'private late'
    value = execution(tmp_path, lambda context: pool.execute(tool, 2))
    try:
        assert started.wait(2)
        assert value.context.budget.summary()['tool_in_flight'] == 1
        if stop == 'durable': assert cancel(value)['underlying_calls_stopped'] is None
        else: value.context.cancel_event.set()
        assert value.finished.wait(.6) and len(value.errors) == 1
        assert isinstance(value.errors[0], JobCancelled)
        journal = RunJournal(value.store)
        saved = journal.get('synthetic-a', 'chat-a', value.context.run_id)
        assert saved['status'] == 'cancelled' and saved['budget']['tool_in_flight'] == 1
        assert saved['budget']['tool_count_observed_at'] == 'snapshot_creation'
        rejected = RunContext('synthetic-b')
        with pytest.raises(RuntimeLimit) as busy, activate_run(rejected):
            pool.execute(lambda: pytest.fail('slot prematurely returned'), .2)
        assert busy.value.code == 'TOOL_CAPACITY' and rejected.budget.summary()['tool_in_flight'] == 0
    finally:
        release.set(); value.thread.join(3); pool.shutdown(wait=True)
    assert value.context.budget.summary()['tool_in_flight'] == 0
    assert journal.get('synthetic-a', 'chat-a', value.context.run_id) == saved


def test_multiple_actual_futures_share_one_run_count_without_double_charging():
    from contextvars import copy_context
    from threading import Thread
    pool = BoundedToolRuntime(max_workers=2)
    context = RunContext('synthetic-a')
    started = [Event(), Event()]; release = Event(); errors = []
    threads = []
    def call(index):
        started[index].set(); assert release.wait(3)
        return index
    def invoke(index):
        try: assert pool.execute(lambda: call(index), 2) == index
        except BaseException as error: errors.append(error)
    try:
        with activate_run(context):
            for index in range(2):
                copied = copy_context()
                thread = Thread(target=copied.run, args=(invoke, index), daemon=True)
                threads.append(thread); thread.start()
            assert all(event.wait(2) for event in started)
            assert context.budget.summary()['tool_in_flight'] == 2
            assert context.budget.summary()['tool_calls'] == 0
            release.set()
            for thread in threads: thread.join(3)
            pool.shutdown(wait=True)
            assert not errors and context.budget.summary()['tool_in_flight'] == 0
    finally:
        release.set()
        for thread in threads: thread.join(3)
        pool.shutdown(wait=True)


def test_repeated_completion_callback_does_not_decrement_twice_or_release_twice(pool, monkeypatch):
    submit = pool._pool.submit
    def with_double_callback(*args, **kwargs):
        future = submit(*args, **kwargs)
        register = future.add_done_callback
        def add(callback):
            def twice(value): callback(value); callback(value)
            register(twice)
        future.add_done_callback = add
        return future
    monkeypatch.setattr(pool._pool, 'submit', with_double_callback)
    context = RunContext('synthetic-a')
    with activate_run(context):
        assert pool.execute(lambda: 'first', 1) == 'first'
        assert pool.execute(lambda: 'second', 1) == 'second'
    pool.shutdown(wait=True)
    assert context.budget.summary()['tool_in_flight'] == 0


def test_unbound_future_does_not_create_or_touch_run_budget(pool, monkeypatch):
    from agent.run_context import current_run
    assert current_run() is None
    def deny(*args, **kwargs): pytest.fail('unbound tool touched a Run budget')
    monkeypatch.setattr(RunBudget, 'begin_tool_operation', deny)
    monkeypatch.setattr(RunBudget, 'finish_tool_operation', deny)
    assert pool.execute(lambda: 'legacy', 1) == 'legacy'


def test_invalid_finish_cannot_make_resource_count_negative():
    budget = RunBudget()
    with pytest.raises(RuntimeError): budget.finish_tool_operation()
    assert budget.summary()['tool_in_flight'] == 0


@pytest.mark.parametrize('number,scope,accepted', [
    (0, 'bound_tool_runtime_futures', True), (2, 'bound_tool_runtime_futures', True),
    (True, 'bound_tool_runtime_futures', False), (-1, 'bound_tool_runtime_futures', False),
    (1.0, 'bound_tool_runtime_futures', False), ('1', 'bound_tool_runtime_futures', False),
    (1, 'private forged scope', False), (1, None, False),
])
def test_terminal_journal_strictly_accepts_only_scoped_resource_count(tmp_path, number, scope, accepted):
    from uuid import uuid4
    from agent.routing.demand import DialogueStateStore
    journal = RunJournal(DialogueStateStore(tmp_path/'task.db')); run_id = uuid4().hex
    journal.start(run_id, 'synthetic-a', 'chat-a')
    journal.finish(run_id, 'synthetic-a', 'chat-a', status='done', budget={
        'tool_in_flight': number, 'tool_wait_scope': scope, 'model_calls': 1,
        'tool_count_observed_at': 'private forged timestamp', 'private payload': 'never store'})
    saved = journal.get('synthetic-a', 'chat-a', run_id)['budget']
    assert saved['model_calls'] == 1 and 'private' not in json.dumps(saved)
    if accepted:
        assert saved['tool_in_flight'] == number
        assert saved['tool_wait_scope'] == 'bound_tool_runtime_futures'
        assert saved['tool_count_observed_at'] == 'snapshot_creation'
    else:
        assert not {'tool_in_flight', 'tool_wait_scope', 'tool_count_observed_at'} & saved.keys()


def test_actual_city_cancel_records_live_tool_without_late_journal_or_artifact_write(runtime, monkeypatch, pool):
    from threading import Thread
    from agent import tool_runtime
    from agent.run_context import current_run
    from agent.run_cancellation import request_run_cancel
    from agent.commands import read_command_status
    from agent.trace import JobCancelled
    from agent.travel import journey
    monkeypatch.setattr(tool_runtime, '_tool_runtime', pool)
    original = journey.urlopen
    started, release, ended, finished = Event(), Event(), Event(), Event()
    seen, errors = {}, []
    def open(*args, **kwargs):
        context = current_run()
        seen.update(context=context, run_id=context.run_id, conversation_id=context.conversation_id)
        assert context.budget.summary()['tool_in_flight'] == 1
        started.set()
        try: assert release.wait(3); return original(*args, **kwargs)
        finally: ended.set()
    monkeypatch.setattr(journey, 'urlopen', open)
    def run():
        try: runtime.agent.chat_enhanced('synthetic-a', '杭州一日游', command_id='d'*32)
        except BaseException as error: errors.append(error)
        finally: finished.set()
    thread = Thread(target=run, daemon=True); thread.start()
    try:
        assert started.wait(3)
        receipt = request_run_cancel(runtime.agent._dialogue_store.path, 'synthetic-a', seen['conversation_id'], seen['run_id'])
        assert receipt['underlying_calls_stopped'] is None
        assert finished.wait(.6) and not ended.is_set()
        assert len(errors) == 1 and isinstance(errors[0], JobCancelled)
        journal = RunJournal(runtime.agent._dialogue_store)
        saved = journal.get('synthetic-a', seen['conversation_id'], seen['run_id'])
        assert saved['status'] == 'cancelled'
        assert saved['budget']['tool_in_flight'] == 1
        assert saved['budget']['tool_count_observed_at'] == 'snapshot_creation'
        assert read_command_status('synthetic-a', 'd'*32)['status'] == 'cancelled'
        assert not journal.observations('synthetic-a', seen['conversation_id'], seen['run_id'])
        assert journal.public_plan('synthetic-a', seen['conversation_id'], seen['run_id']) is None
        assert not runtime.agent.short_term_memory.get_conversation_history(seen['conversation_id'])
    finally:
        release.set(); thread.join(3); pool.shutdown(wait=True)
    assert ended.is_set() and not thread.is_alive()
    assert seen['context'].budget.summary()['tool_in_flight'] == 0
    assert journal.get('synthetic-a', seen['conversation_id'], seen['run_id']) == saved
    assert len(runtime.model.calls) == len(runtime.provider.requests) == 1
    assert not journal.observations('synthetic-a', seen['conversation_id'], seen['run_id'])
    assert journal.public_plan('synthetic-a', seen['conversation_id'], seen['run_id']) is None
    assert not runtime.agent.short_term_memory.get_conversation_history(seen['conversation_id'])


def test_destination_only_avoids_jev_even_if_existing_full_route_jev_is_active(jev):
    from agent.routing import Router
    from agent.intent import IntentRecognizer
    calls, control = jev
    control['choice'] = 'travel_plan'
    demand = Router(IntentRecognizer()).understand('我要去国家图书馆')
    assert (demand.source, demand.domain, demand.act) == ('rules', 'travel', 'plan')
    assert demand.rule == 'explicit_route' and not calls
    assert demand.routing['outcome'] == 'deterministic_control' and demand.routing['applied'] is False
