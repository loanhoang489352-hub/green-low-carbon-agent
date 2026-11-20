"""Storage and post-decode faults complement the live-reader contract suite."""
import json
import sqlite3
import sys

import pytest

import memory.short_term as stm
from memory.short_term import ShortTermMemory

MARKER = {'command_id': 'b' * 32, 'claim_token': 'synthetic', 'run_id': 'run-fault56'}


@pytest.fixture
def memory(tmp_path):
    value = ShortTermMemory(str(tmp_path / 'synthetic-fault.db'))
    assert value.add_messages('chat-fault56', [{'role': 'assistant', 'content': '合成回答',
        'metadata': {'command_marker': MARKER, 'command_result': {'payload': {'message': '合成回答'}}}}], user_id='synthetic')
    try:
        yield value
    finally:
        from db.connection import close_all
        close_all()


def read(memory):
    return memory.read_command_result('chat-fault56', 'synthetic', MARKER)


def test_corrupt_sqlite_returns_none_without_recreating_or_repairing(memory):
    from db.connection import close_all
    close_all()
    raw = b'not-sqlite-synthetic-private'
    memory.db_path.write_bytes(raw)
    assert read(memory) is None
    assert memory.db_path.read_bytes() == raw


def test_read_connection_failure_logs_type_only(memory, monkeypatch, caplog):
    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('synthetic-private-path-and-message')
    monkeypatch.setattr(stm.sqlite3, 'connect', unavailable)
    assert read(memory) is None
    assert 'synthetic-private-path-and-message' not in caplog.text


def test_post_decode_deepcopy_recursion_is_unavailable(memory, monkeypatch):
    depth = sys.getrecursionlimit() * 2 // 3
    nested = '{"nested":' * depth + '0' + '}' * depth
    raw = '[{"role":"assistant","metadata":{"command_marker":' + json.dumps(MARKER) + ',"command_result":{"payload":' + nested + '}}}]'
    conn = memory._get_conn()
    conn.execute('UPDATE conversations SET payload=? WHERE conversation_id=?', (raw, 'chat-fault56'))
    conn.commit()
    original, reached = stm.deepcopy, []
    def copy(value):
        reached.append(True)
        return original(value)
    monkeypatch.setattr(stm, 'deepcopy', copy)
    assert read(memory) is None
    assert reached == [True]  # JSON decoding succeeded; the actual copy failed.
    assert conn.execute('SELECT payload FROM conversations').fetchone()[0] == raw
