"""Durable retention must not delete newly committed history via stale RAM.

Real temporary SQLite, including a competing writer and transaction rollback.
"""
from copy import deepcopy
from datetime import datetime, timedelta
import sqlite3
from threading import Event, Thread

import pytest

from memory.short_term import ShortTermMemory
import memory.short_term as stm

NOW = datetime(2026, 11, 9, 12, 0, 0)


class Clock(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.setattr(stm, 'datetime', Clock)
    result = ShortTermMemory(str(tmp_path / 'synthetic.db'))
    result._get_conn = lambda: sqlite3.connect(result.db_path, timeout=0.05)
    result._release = lambda conn: conn.close()
    return result


def add(memory, cid='owned', owner='synthetic-a', content='合成原文'):
    assert memory.add_messages(cid, [{'role': 'user', 'content': content}], user_id=owner)


def age(memory, cid='owned', days=181, cache=True):
    timestamp = (NOW - timedelta(days=days)).isoformat()
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET last_activity=? WHERE conversation_id=?', (timestamp, cid))
    if cache and cid in memory.metadata:
        memory.metadata[cid]['last_activity'] = timestamp
    return timestamp


def snapshot(memory):
    with sqlite3.connect(memory.db_path) as conn:
        return [conn.execute('SELECT * FROM ' + table + ' ORDER BY conversation_id').fetchall()
                for table in ('conversations', 'conversation_meta')]


def clone(memory):
    result = ShortTermMemory(str(memory.db_path))
    result._get_conn = lambda: sqlite3.connect(result.db_path, timeout=5)
    result._release = lambda conn: conn.close()
    return result


def test_stale_expired_cache_cannot_delete_newer_commit(memory):
    add(memory)
    age(memory)
    second = clone(memory)
    add(second, content='已成功保存的新消息')
    before = snapshot(memory)
    assert memory.cleanup_expired() == 0
    assert snapshot(memory) == before
    assert len(second.get_archived_history('owned', user_id='synthetic-a')) == 2


def test_current_durable_expiry_is_not_missed_by_fresh_cache(memory):
    add(memory)
    age(memory, cache=False)
    assert memory.cleanup_expired() == 1
    assert snapshot(memory) == [[], []]
    assert 'owned' not in memory._cache and 'owned' not in memory.metadata
    assert 'owned' not in memory.working_memory


def test_unknown_to_this_instance_expired_history_is_cleaned(memory):
    second = clone(memory)
    add(second, cid='second-only')
    age(second, cid='second-only')
    assert 'second-only' not in memory.metadata
    assert memory.cleanup_expired() == 1
    assert snapshot(memory) == [[], []]


def test_two_table_delete_and_cache_cleanup_are_idempotent(memory):
    add(memory)
    age(memory)
    assert memory.cleanup_expired() == 1
    assert memory.cleanup_expired() == 0
    assert snapshot(memory) == [[], []]


@pytest.mark.parametrize('offset,deleted', [(timedelta(microseconds=-1), True),
                                          (timedelta(0), False),
                                          (timedelta(microseconds=1), False)])
def test_exact_retention_cutoff(memory, offset, deleted):
    add(memory)
    timestamp = NOW - timedelta(days=memory.CONVERSATION_TTL_DAYS) + offset
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET last_activity=? WHERE conversation_id=?',
                     (timestamp.isoformat(), 'owned'))
    assert memory.cleanup_expired() == int(deleted)
    assert bool(snapshot(memory)[0]) != deleted


@pytest.mark.parametrize('value', [None, '', 'bad-time-private-data', 12,
                                   '2026-99-99', '2020-01-01T00:00:00+00:00',
                                   '9999-12-31T00:00:00'])
def test_unknown_invalid_aware_and_future_timestamps_are_not_deleted(memory, value):
    add(memory)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute('UPDATE conversation_meta SET last_activity=? WHERE conversation_id=?', (value, 'owned'))
    before = snapshot(memory)
    assert memory.cleanup_expired() == 0
    assert snapshot(memory) == before


def test_other_owner_fresh_history_and_message_text_are_not_touched(memory):
    add(memory)
    age(memory)
    add(memory, cid='other', owner='synthetic-b', content='private-marker-not-for-retention')
    other = memory.get_archived_history('other', user_id='synthetic-b')
    assert memory.cleanup_expired() == 1
    assert memory.get_archived_history('other', user_id='synthetic-b') == other


def test_orphan_metadata_can_expire_but_payload_without_metadata_is_not_guessed(memory):
    add(memory, cid='no-meta')
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("DELETE FROM conversation_meta WHERE conversation_id='no-meta'")
        conn.execute('INSERT INTO conversation_meta(conversation_id,last_activity) VALUES(?,?)',
                     ('meta-only', (NOW - timedelta(days=181)).isoformat()))
    assert memory.cleanup_expired() == 1
    with sqlite3.connect(memory.db_path) as conn:
        assert conn.execute('SELECT conversation_id FROM conversations').fetchall() == [('no-meta',)]
        assert conn.execute('SELECT * FROM conversation_meta').fetchall() == []


def test_batch_failure_rolls_back_both_tables_and_all_caches(memory, caplog):
    for cid in ('old-a', 'old-b'):
        add(memory, cid=cid)
        age(memory, cid=cid)
    before = snapshot(memory), deepcopy(memory._cache), deepcopy(memory.metadata), deepcopy(memory.working_memory)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("CREATE TRIGGER fail_second_delete BEFORE DELETE ON conversation_meta "
                     "WHEN OLD.conversation_id='old-b' BEGIN SELECT RAISE(ABORT,'private-fault-detail'); END")
    assert memory.cleanup_expired() == 0
    assert (snapshot(memory), memory._cache, memory.metadata, memory.working_memory) == before
    assert 'private-fault-detail' not in caplog.text


@pytest.mark.parametrize('failure', ['connect', 'read', 'locked'])
def test_storage_failure_is_no_deletion_without_cache_mutation(memory, monkeypatch, failure):
    add(memory)
    age(memory)
    before = snapshot(memory), deepcopy(memory._cache), deepcopy(memory.metadata), deepcopy(memory.working_memory)
    blocker = None
    if failure == 'connect':
        def unavailable():
            raise sqlite3.OperationalError('private-connection-detail')
        monkeypatch.setattr(memory, '_get_conn', unavailable)
    elif failure == 'read':
        def denied():
            conn = sqlite3.connect(memory.db_path)
            conn.set_authorizer(lambda event, *rest: sqlite3.SQLITE_DENY if event == sqlite3.SQLITE_READ else sqlite3.SQLITE_OK)
            return conn
        monkeypatch.setattr(memory, '_get_conn', denied)
    else:
        blocker = sqlite3.connect(memory.db_path)
        blocker.execute('BEGIN IMMEDIATE')
    try:
        assert memory.cleanup_expired() == 0
    finally:
        if blocker:
            blocker.rollback()
            blocker.close()
    assert (snapshot(memory), memory._cache, memory.metadata, memory.working_memory) == before


def test_cleanup_never_reads_raw_payload_or_delegates_unlocked_delete(memory, monkeypatch):
    add(memory)
    age(memory)
    statements = []
    def audited():
        conn = sqlite3.connect(memory.db_path)
        conn.set_trace_callback(statements.append)
        def authorize(event, table, column, *rest):
            return sqlite3.SQLITE_DENY if event == sqlite3.SQLITE_READ and column == 'payload' else sqlite3.SQLITE_OK
        conn.set_authorizer(authorize)
        return conn
    monkeypatch.setattr(memory, '_get_conn', audited)
    monkeypatch.setattr(memory, 'delete_conversation', lambda *args: pytest.fail('unlocked delegate forbidden'))
    assert memory.cleanup_expired() == 1
    assert statements[0] == 'BEGIN IMMEDIATE'
    assert statements[-1] == 'COMMIT'


def test_competing_writer_waits_for_retention_transaction_and_only_adds_new_text(memory, monkeypatch):
    add(memory, content='expired-old-text')
    age(memory)
    writer = clone(memory)
    entered, finished = Event(), Event()
    checks, outcomes, threads = [], [], []
    def append():
        entered.set()
        try:
            outcomes.append(writer.add_messages('owned', [{'role': 'user', 'content': 'fresh-after-delete'}], user_id='synthetic-a'))
        finally:
            finished.set()
    def connect():
        conn = sqlite3.connect(memory.db_path)
        def trace(sql):
            if sql.startswith('SELECT conversation_id, last_activity FROM conversation_meta'):
                thread = Thread(target=append)
                threads.append(thread)
                thread.start()
                assert entered.wait(5)
                checks.append(not finished.wait(0.05))
        conn.set_trace_callback(trace)
        return conn
    monkeypatch.setattr(memory, '_get_conn', connect)
    assert memory.cleanup_expired() == 1
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()
    assert checks == [True] and outcomes == [True]
    archive = writer.get_archived_history('owned', user_id='synthetic-a')
    assert [item['content'] for item in archive] == ['fresh-after-delete']


def test_corrupt_payload_does_not_prevent_expired_metadata_cleanup(memory):
    add(memory)
    age(memory)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("UPDATE conversations SET payload='not-json' WHERE conversation_id='owned'")
    assert memory.cleanup_expired() == 1
    assert snapshot(memory) == [[], []]
