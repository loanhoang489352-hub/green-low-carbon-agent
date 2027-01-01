"""Task-state commit fences on synthetic real SQLite, including writer waits."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
from threading import Event

import pytest

from agent.routing.demand import DialogueStateStore
from agent.routing.state_version import StateConflict
from agent.run_context import RunContext, activate_run, bind_run_journal
from agent.tool_runtime import RunBudget, RuntimeLimit
from agent.trace import JobCancelled


USER, CONVERSATION = 'synthetic-80', 'state-commit-80'


class ConnectionObserver:
    """Keep real transactions; instrument before/after a real SQL execution."""
    def __init__(self, connection, *, before=None, after=None):
        self.connection = connection
        self.before = before
        self.after = after

    def execute(self, statement, *args, **kwargs):
        if self.before is not None:
            self.before(statement)
        cursor = self.connection.execute(statement, *args, **kwargs)
        if self.after is not None:
            self.after(statement)
        return cursor

    def __getattr__(self, name):
        return getattr(self.connection, name)

    @property
    def row_factory(self):
        return self.connection.row_factory

    @row_factory.setter
    def row_factory(self, value):
        self.connection.row_factory = value


def is_state_write(statement):
    return statement.startswith(('INSERT INTO dialogue_state(', 'UPDATE dialogue_state SET'))


def make_case(tmp_path, *, existing=False):
    store = DialogueStateStore(tmp_path / 'synthetic-state.db')
    # Schema creation and any initial accepted state precede the tested Run.
    initial = store.load_for_update(USER, CONVERSATION)
    if existing:
        initial['goal'] = 'accepted-before-run'
        store.save(USER, CONVERSATION, initial)
    clock = [0.0]
    context = RunContext(USER, CONVERSATION,
                         budget=RunBudget(clock=lambda: clock[0], timeout_seconds=20))
    return store, context, clock


def stop_run(context, clock, stop):
    if stop == 'cancel':
        context.cancel_event.set()
    elif stop == 'deadline':
        clock[0] = 20.0  # Exact deadline is already expired, not just beyond it.


def assert_store(store, *, existing, saved):
    snapshot = store.load_for_update(USER, CONVERSATION)
    expected = {'goal': 'late-state'} if saved else ({'goal': 'accepted-before-run'} if existing else {})
    assert dict(snapshot) == expected
    assert snapshot.revision == int(existing) + int(saved)
    assert snapshot._exists is (existing or saved)
    return snapshot


def assert_receipts(context, *, existing, saved, expected_status):
    value = context.journal.get(USER, CONVERSATION, context.run_id)
    assert value['status'] == expected_status
    expected = [{'state_revision': int(existing) + 1, 'guarded': 1}] if saved else []
    assert value['state_commits'] == expected


@pytest.mark.parametrize('existing', [False, True], ids=['insert', 'update'])
@pytest.mark.parametrize('guarded', [False, True], ids=['legacy-dict', 'snapshot'])
@pytest.mark.parametrize('durable', [False, True], ids=['local-run', 'journal-run'])
@pytest.mark.parametrize('stop', ['none', 'cancel', 'deadline'])
def test_stop_after_state_write_rolls_back_state_and_receipt(
        tmp_path, monkeypatch, existing, guarded, durable, stop):
    store, context, clock = make_case(tmp_path, existing=existing)
    writes, returned = [], []
    state = None

    def execute():
        nonlocal state
        with activate_run(context):
            if durable:
                bind_run_journal(store)
            state = store.load_for_update(USER, CONVERSATION) if guarded else dict(store.load(USER, CONVERSATION))
            state['goal'] = 'late-state'
            connect = store._connect
            def after(statement):
                if is_state_write(statement):
                    writes.append(statement)
                    stop_run(context, clock, stop)
            monkeypatch.setattr(store, '_connect', lambda: ConnectionObserver(connect(), after=after))
            returned.append(store.save(USER, CONVERSATION, state))

    if stop == 'none':
        execute()
        expected_status, saved = 'done', True
        assert returned == [None]
    else:
        with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit) as caught:
            execute()
        if stop == 'deadline':
            assert caught.value.code == 'RUN_DEADLINE'
        expected_status, saved = ('cancelled' if stop == 'cancel' else 'failed'), False
        assert returned == []
    assert len(writes) == 1
    assert context.status == expected_status
    assert_store(store, existing=existing, saved=saved)
    if guarded:
        assert state.revision == int(existing) + int(saved)
        assert state._exists is (existing or saved)
    if durable:
        value = context.journal.get(USER, CONVERSATION, context.run_id)
        assert value['status'] == expected_status
        assert value['state_commits'] == ([{'state_revision': int(existing) + 1, 'guarded': int(guarded)}] if saved else [])


@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_stop_after_receipt_write_still_rolls_back_all_pending_changes(tmp_path, monkeypatch, stop):
    store, context, clock = make_case(tmp_path, existing=True)
    snapshot = None
    receipts = []
    with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit):
        with activate_run(context):
            bind_run_journal(store)
            original = context.journal.record_state_commit
            def record(*args, **kwargs):
                result = original(*args, **kwargs)
                receipts.append(kwargs['revision'])
                stop_run(context, clock, stop)
                return result
            monkeypatch.setattr(context.journal, 'record_state_commit', record)
            snapshot = store.load_for_update(USER, CONVERSATION)
            snapshot['goal'] = 'late-state'
            store.save(USER, CONVERSATION, snapshot)
    assert receipts == [2]
    assert_store(store, existing=True, saved=False)
    assert snapshot.revision == 1 and snapshot._exists is True
    assert_receipts(context, existing=True, saved=False,
                    expected_status='cancelled' if stop == 'cancel' else 'failed')


@pytest.mark.parametrize('existing', [False, True], ids=['insert', 'update'])
@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_stop_while_waiting_for_real_sqlite_writer_prevents_late_commit(
        tmp_path, monkeypatch, existing, stop):
    store, context, clock = make_case(tmp_path, existing=existing)
    prepared, allow_write, waiting = Event(), Event(), Event()
    observed = {}

    def execute():
        with activate_run(context):
            bind_run_journal(store)
            snapshot = store.load_for_update(USER, CONVERSATION)
            snapshot['goal'] = 'late-state'
            observed['snapshot'] = snapshot
            connect = store._connect
            def before(statement):
                if is_state_write(statement):
                    waiting.set()
            monkeypatch.setattr(store, '_connect', lambda: ConnectionObserver(connect(), before=before))
            prepared.set()
            assert allow_write.wait(5)
            store.save(USER, CONVERSATION, snapshot)
            observed['save_returned'] = True

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(execute)
        try:
            assert prepared.wait(5)
            with closing(sqlite3.connect(store.path, timeout=5)) as blocker:
                blocker.execute('BEGIN IMMEDIATE')
                allow_write.set()
                assert waiting.wait(5)
                stop_run(context, clock, stop)
                assert not future.done()
                blocker.commit()
            with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit):
                future.result(timeout=5)
        finally:
            allow_write.set()
    assert 'save_returned' not in observed
    assert_store(store, existing=existing, saved=False)
    assert observed['snapshot'].revision == int(existing)
    assert observed['snapshot']._exists is existing
    assert_receipts(context, existing=existing, saved=False,
                    expected_status='cancelled' if stop == 'cancel' else 'failed')


@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_already_stopped_run_never_reaches_state_write(tmp_path, monkeypatch, stop):
    store, context, clock = make_case(tmp_path, existing=True)
    snapshot = None
    with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit):
        with activate_run(context):
            bind_run_journal(store)
            snapshot = store.load_for_update(USER, CONVERSATION)
            snapshot['goal'] = 'late-state'
            connect = store._connect
            def before(statement):
                assert not is_state_write(statement), 'Stopped Run reached SQL mutation'
            monkeypatch.setattr(store, '_connect', lambda: ConnectionObserver(connect(), before=before))
            stop_run(context, clock, stop)
            store.save(USER, CONVERSATION, snapshot)
    assert_store(store, existing=True, saved=False)
    assert snapshot.revision == 1
    assert_receipts(context, existing=True, saved=False,
                    expected_status='cancelled' if stop == 'cancel' else 'failed')


def test_receipt_failure_keeps_original_error_and_rolls_back_state(tmp_path, monkeypatch):
    store, context, clock = make_case(tmp_path, existing=True)
    error = sqlite3.OperationalError('synthetic transaction failure')
    snapshot = None
    with pytest.raises(sqlite3.OperationalError) as caught:
        with activate_run(context):
            bind_run_journal(store)
            original = context.journal.record_state_commit
            def fail(*args, **kwargs):
                original(*args, **kwargs)
                stop_run(context, clock, 'cancel')
                raise error
            monkeypatch.setattr(context.journal, 'record_state_commit', fail)
            snapshot = store.load_for_update(USER, CONVERSATION)
            snapshot['goal'] = 'late-state'
            store.save(USER, CONVERSATION, snapshot)
    assert caught.value is error
    assert_store(store, existing=True, saved=False)
    assert snapshot.revision == 1
    assert_receipts(context, existing=True, saved=False, expected_status='failed')


def test_stale_snapshot_conflict_is_not_replaced_by_stop_signal(tmp_path, monkeypatch):
    store, context, clock = make_case(tmp_path, existing=True)
    stale = store.load_for_update(USER, CONVERSATION)
    store.save(USER, CONVERSATION, {'goal': 'accepted-concurrent-writer'})
    stale['goal'] = 'late-state'
    with pytest.raises(StateConflict):
        with activate_run(context):
            bind_run_journal(store)
            connect = store._connect
            def after(statement):
                if is_state_write(statement):
                    stop_run(context, clock, 'cancel')
            monkeypatch.setattr(store, '_connect', lambda: ConnectionObserver(connect(), after=after))
            store.save(USER, CONVERSATION, stale)
    actual = store.load_for_update(USER, CONVERSATION)
    assert dict(actual) == {'goal': 'accepted-concurrent-writer'} and actual.revision == 2
    assert stale.revision == 1
    assert_receipts(context, existing=True, saved=False, expected_status='conflicted')


@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_stop_after_successful_save_does_not_revoke_previous_commit(tmp_path, stop):
    store, context, clock = make_case(tmp_path, existing=True)
    snapshot = None
    with pytest.raises(JobCancelled if stop == 'cancel' else RuntimeLimit):
        with activate_run(context):
            bind_run_journal(store)
            snapshot = store.load_for_update(USER, CONVERSATION)
            snapshot['goal'] = 'late-state'
            assert store.save(USER, CONVERSATION, snapshot) is None
            stop_run(context, clock, stop)
    assert_store(store, existing=True, saved=True)
    assert snapshot.revision == 2
    assert_receipts(context, existing=True, saved=True,
                    expected_status='cancelled' if stop == 'cancel' else 'failed')


@pytest.mark.parametrize('existing', [False, True], ids=['insert', 'update'])
@pytest.mark.parametrize('guarded', [False, True], ids=['legacy-dict', 'snapshot'])
def test_unscoped_save_keeps_legacy_compatibility(tmp_path, existing, guarded):
    store, _, _ = make_case(tmp_path, existing=existing)
    snapshot = store.load_for_update(USER, CONVERSATION) if guarded else store.load(USER, CONVERSATION)
    snapshot['goal'] = 'late-state'
    assert store.save(USER, CONVERSATION, snapshot) is None
    assert_store(store, existing=existing, saved=True)
    with closing(sqlite3.connect(store.path)) as conn:
        row = conn.execute('SELECT state,revision FROM dialogue_state WHERE user_id=? AND conversation_id=?',
                           (USER, CONVERSATION)).fetchone()
        assert json.loads(row[0]) == {'goal': 'late-state'}
        assert row[1] == int(existing) + 1
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='agent_state_commits'").fetchone()
