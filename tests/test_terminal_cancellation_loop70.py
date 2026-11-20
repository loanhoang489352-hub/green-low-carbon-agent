"""Cancellation during terminal persistence, using synthetic real SQLite runs."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import sqlite3
from threading import Event

import pytest

from agent.routing.demand import DialogueStateStore
from agent.run_context import RunContext, activate_run, bind_run_journal
from agent.run_journal import RunJournal
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_structured_itinerary_loop6 import proposal, set_generator


@pytest.mark.parametrize('status', ['done', 'partial', 'waiting_user'])
@pytest.mark.parametrize('stop', ['cancel', 'deadline', 'none'])
def test_no_command_checks_stop_after_terminal_write(tmp_path, monkeypatch, status, stop):
    clock = [0.0]
    context = RunContext('synthetic-70', 'cid-70', budget=RunBudget(clock=lambda: clock[0]))
    context.completion_status = status
    store = DialogueStateStore(tmp_path / 'state.db')
    connect = store._connect
    observed = []

    def instrumented_connection():
        conn = connect()
        def on_statement(sql):
            if sql.startswith('UPDATE agent_runs SET status=') and f"status='{status}'" in sql:
                observed.append(sql)
                if stop == 'cancel':
                    context.cancel_event.set()
                elif stop == 'deadline':
                    clock[0] = context.budget.timeout_seconds + 1
        conn.set_trace_callback(on_statement)
        return conn

    monkeypatch.setattr(store, '_connect', instrumented_connection)
    def execute():
        with activate_run(context):
            bind_run_journal(store)

    if stop == 'none':
        execute()
        expected = status
    else:
        with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit):
            execute()
        expected = 'cancelled' if stop == 'cancel' else 'failed'
    assert len(observed) == 1
    assert context.status == expected
    assert context.journal.get(context.user_id, context.conversation_id, context.run_id)['status'] == expected


def test_cancel_while_terminal_transaction_waits_for_real_writer(tmp_path, monkeypatch):
    context = RunContext('synthetic-70', 'cid-locked')
    store = DialogueStateStore(tmp_path / 'state.db')
    entered, release_worker, waiting = Event(), Event(), Event()
    original_finish = RunJournal.finish

    def finish_after_lock(self, *args, **kwargs):
        if kwargs['status'] == 'done':
            entered.set()
            assert release_worker.wait(5)
        return original_finish(self, *args, **kwargs)

    original_connection = RunJournal._connection
    @contextmanager
    def observed_connection(self):
        with original_connection(self) as conn:
            conn.set_trace_callback(lambda sql: waiting.set() if sql == 'BEGIN IMMEDIATE' else None)
            yield conn

    monkeypatch.setattr(RunJournal, 'finish', finish_after_lock)
    def execute():
        with activate_run(context):
            bind_run_journal(store)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(execute)
        try:
            assert entered.wait(5)
            with sqlite3.connect(store.path) as blocker:
                blocker.execute('BEGIN IMMEDIATE')
                monkeypatch.setattr(RunJournal, '_connection', observed_connection)
                release_worker.set()
                assert waiting.wait(5)
                context.cancel_event.set()
                assert not future.done()
                blocker.commit()
            with pytest.raises(JobCancelled):
                future.result(timeout=5)
        finally:
            release_worker.set()
    assert context.journal.get(context.user_id, context.conversation_id, context.run_id)['status'] == 'cancelled'


@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_enhanced_entry_without_command_observes_final_stop(itinerary_chat, monkeypatch, stop):
    from agent.run_context import current_run
    agent, _, _, _ = itinerary_chat
    set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    signal = Event()
    original = RunJournal.finish
    def finish(self, *args, **kwargs):
        if kwargs['status'] in ('done', 'partial', 'waiting_user'):
            if stop == 'cancel':
                signal.set()
            else:
                budget = current_run().budget
                budget._started_at = budget.clock() - budget.timeout_seconds - 1
        return original(self, *args, **kwargs)
    monkeypatch.setattr(RunJournal, 'finish', finish)
    with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit):
        agent.chat_enhanced('synthetic-70', '杭州一日游', start_new=True, cancel_event=signal)
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        row = conn.execute('SELECT status,error_code FROM agent_runs').fetchone()
    assert row == (('cancelled', 'CANCELLED') if stop == 'cancel' else ('failed', 'RUN_DEADLINE'))
