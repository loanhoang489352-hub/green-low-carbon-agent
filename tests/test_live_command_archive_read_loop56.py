"""Real WAL transaction and bounded active-command reads on synthetic archives."""
from copy import deepcopy
import json
import sqlite3
from types import SimpleNamespace

import pytest

import memory.short_term as stm
from memory.short_term import ShortTermMemory

OWNER, CID = 'synthetic-loop56', 'chat-loop56'
MARKER = {'command_id': 'a' * 32, 'claim_token': 'synthetic-claim', 'run_id': 'run-loop56'}
ARTIFACT = {'schema_version': 1, **MARKER, 'payload': {'message': '已提交合成结果 🟢'}}
LIMIT = 16 * 1024 * 1024


@pytest.fixture
def archive(tmp_path):
    memory = ShortTermMemory(str(tmp_path / 'synthetic-history.db'))
    message = {'role': 'assistant', 'content': '已提交合成结果 🟢',
               'metadata': {'command_marker': deepcopy(MARKER), 'command_result': deepcopy(ARTIFACT)}}
    assert memory.add_messages(CID, [message], user_id=OWNER)
    writer = memory._get_conn()
    assert not writer.in_transaction
    value = SimpleNamespace(memory=memory, writer=writer, message=message)
    try:
        yield value
    finally:
        if value.writer.in_transaction:
            value.writer.rollback()
        value.writer.close()
        from db.connection import close_all
        close_all()


def write(archive, value, *, raw=False, commit=True):
    archive.writer.execute('UPDATE conversations SET payload=? WHERE conversation_id=?',
                           (value if raw else json.dumps(value, ensure_ascii=False), CID))
    if commit:
        archive.writer.commit()


def read(archive, owner=OWNER):
    return archive.memory.read_command_result(CID, owner, MARKER)


def test_active_read_never_borrows_writer_connection(archive, monkeypatch):
    monkeypatch.setattr(archive.memory, '_get_conn', lambda: pytest.fail('command read borrowed writer'))
    assert read(archive) == ARTIFACT


def test_uncommitted_result_is_not_recoverable(archive):
    message = deepcopy(archive.message)
    message['metadata']['command_result']['payload']['message'] = '尚未提交的合成结果'
    write(archive, [message], commit=False)
    assert archive.writer.in_transaction
    assert read(archive) == ARTIFACT
    assert archive.writer.in_transaction
    archive.writer.commit()
    assert read(archive)['payload']['message'] == '尚未提交的合成结果'


def test_oversized_archive_is_not_decoded(archive, monkeypatch):
    write(archive, json.dumps([archive.message]) + ' ' * LIMIT, raw=True)
    original, decoded = json.loads, []
    def checked(value, *args, **kwargs):
        if isinstance(value, str) and len(value.encode('utf-8')) > LIMIT:
            decoded.append(True)
            pytest.fail('oversized archive reached decoder')
        return original(value, *args, **kwargs)
    monkeypatch.setattr(stm.json, 'loads', checked)
    assert read(archive) is None and not decoded


@pytest.mark.parametrize('rounds', [100, 1000])
def test_first_result_survives_long_archive(archive, rounds):
    messages = [archive.message]
    for index in range(rounds):
        messages += [{'role': 'user', 'content': f'合成后续{index}'},
                     {'role': 'assistant', 'content': '回答', 'metadata': None}]
    write(archive, messages)
    assert read(archive) == ARTIFACT


def test_active_read_returns_copy_and_keeps_all_caches(archive):
    before = deepcopy((archive.memory._cache, archive.memory.metadata, archive.memory.working_memory))
    result = read(archive)
    result['payload']['message'] = '修改返回值'
    assert read(archive) == ARTIFACT
    assert (archive.memory._cache, archive.memory.metadata, archive.memory.working_memory) == before


@pytest.mark.parametrize('extra', [0, 1])
def test_exact_utf8_capacity(archive, extra):
    raw = json.dumps([archive.message], ensure_ascii=False)
    raw += ' ' * (LIMIT - len(raw.encode('utf-8')) + extra)
    assert len(raw.encode('utf-8')) == LIMIT + extra and len(raw) < LIMIT
    write(archive, raw, raw=True)
    assert read(archive) == (None if extra else ARTIFACT)


@pytest.mark.parametrize('owner', ['synthetic-foreign', '', None])
def test_unknown_owner_does_not_decode_or_expose_result(archive, monkeypatch, owner):
    monkeypatch.setattr(stm.json, 'loads', lambda *a, **k: pytest.fail('foreign archive decoded'))
    assert read(archive, owner=owner) is None


def test_durable_owner_revocation_overrides_stale_cache(archive):
    archive.writer.execute('UPDATE conversation_meta SET user_id=? WHERE conversation_id=?', ('synthetic-new-owner', CID))
    archive.writer.commit()
    assert archive.memory.metadata[CID]['user_id'] == OWNER
    assert read(archive) is None
    assert read(archive, owner='synthetic-new-owner') == ARTIFACT


def test_uncommitted_owner_change_does_not_hide_committed_result(archive):
    archive.writer.execute('UPDATE conversation_meta SET user_id=? WHERE conversation_id=?', ('synthetic-new-owner', CID))
    assert archive.writer.in_transaction
    assert read(archive) == ARTIFACT
    assert read(archive, owner='synthetic-new-owner') is None
    assert archive.writer.in_transaction
    archive.writer.rollback()
    assert read(archive) == ARTIFACT


@pytest.mark.parametrize('value', [None, {}, 'synthetic-private', [None], [1], [[]]])
def test_malformed_archive_returns_none(archive, value):
    write(archive, value)
    assert read(archive) is None


@pytest.mark.parametrize('metadata', ['synthetic-private', 3, [], [1], True])
def test_bad_assistant_metadata_rejects_entire_read(archive, metadata):
    write(archive, [{'role': 'assistant', 'metadata': metadata}, archive.message])
    assert read(archive) is None


@pytest.mark.parametrize('artifact', [None, [], 'synthetic-private', True, 1])
def test_non_object_artifact_is_not_returned(archive, artifact):
    message = deepcopy(archive.message)
    message['metadata']['command_result'] = artifact
    write(archive, [message])
    assert read(archive) is None


@pytest.mark.parametrize('raw', ['{bad-json', '[' * 1500 + '0' + ']' * 1500])
def test_bad_or_deep_json_is_unavailable(archive, raw):
    write(archive, raw, raw=True)
    assert read(archive) is None


def test_blob_archive_is_not_decoded(archive):
    write(archive, sqlite3.Binary(json.dumps([archive.message]).encode('utf-8')), raw=True)
    assert read(archive) is None


@pytest.mark.parametrize('count', [0, 2])
def test_missing_or_duplicate_marker_is_unavailable(archive, count):
    write(archive, [archive.message] * count)
    assert read(archive) is None


def test_deleted_database_is_not_recreated(archive):
    from db.connection import close_all
    close_all()
    archive.memory.db_path.unlink()
    archive.writer = sqlite3.connect(':memory:')  # Keep fixture teardown independent.
    assert read(archive) is None
    assert not archive.memory.db_path.exists()


def test_read_opens_only_readonly_uri_and_has_sql_size_guard(archive, monkeypatch):
    original, calls, statements = sqlite3.connect, [], []
    def connection(database, *args, **kwargs):
        calls.append(str(database))
        conn = original(database, *args, **kwargs)
        conn.set_trace_callback(statements.append)
        return conn
    monkeypatch.setattr(stm.sqlite3, 'connect', connection)
    assert read(archive) == ARTIFACT
    assert len(calls) == 1 and 'mode=ro' in calls[0]
    assert any('query_only' in statement for statement in statements)
    assert any('CASE' in statement and 'CAST(c.payload AS BLOB)' in statement for statement in statements)
    assert not any(statement.split()[0].upper() in ('INSERT', 'UPDATE', 'DELETE', 'CREATE', 'ALTER', 'COMMIT') for statement in statements)


def test_read_does_not_commit_or_rollback_unrelated_pending_write(archive):
    archive.writer.execute('CREATE TABLE synthetic_pending(value TEXT)')
    archive.writer.commit()
    archive.writer.execute('INSERT INTO synthetic_pending VALUES(?)', ('not committed',))
    assert read(archive) == ARTIFACT and archive.writer.in_transaction
    with sqlite3.connect(archive.memory.db_path) as observer:
        assert observer.execute('SELECT count(*) FROM synthetic_pending').fetchone()[0] == 0
    archive.writer.rollback()


def test_historical_unmarked_messages_are_compatible(archive):
    write(archive, [{'role': 'user', 'content': '第一条'},
                    {'role': 'assistant', 'content': '旧回答'},
                    {'role': 'assistant', 'content': '旧空元数据', 'metadata': {}}, archive.message])
    assert read(archive) == ARTIFACT
