import hashlib
import sqlite3
from types import SimpleNamespace

from agent.commands import (Claim, _current_command,
                            canonical, command_metadata,
                            command_result_metadata,
                            stage_current_command_result)
from memory.short_term import ShortTermMemory


CID = 'atomic-command-57'
OWNER = 'synthetic-owner-57'
COMMAND_ID = 'a' * 32
TOKEN = 'b' * 32
RUN_ID = 'run-atomic-57'


class Context:
    journal = object()
    journal_incomplete = False
    run_id = RUN_ID
    conversation_id = CID

    def checkpoint(self):
        return None

    def assert_owner(self, user_id, conversation_id):
        assert user_id == OWNER
        assert conversation_id == CID


class Ledger:
    def __init__(self):
        self.record = {'user_id': OWNER, 'command_id': COMMAND_ID, 'claim_token': TOKEN,
                       'run_id': RUN_ID, 'conversation_id': CID, 'result_hash': None}

    def get(self, user_id, command_id):
        assert (user_id, command_id) == (OWNER, COMMAND_ID)
        return self.record


def make_result():
    return SimpleNamespace(
        conversation_id=CID,
        message='本地合成回答',
        intent='knowledge_query',
        suggestions=[],
        knowledge_refs=[],
        timestamp='2026-11-10T00:00:00',
        personalization_info={'conversation_commit': {'status': 'deferred', 'saved': False},
                              'profile_commit': {'status': 'saved'}, 'run': {'volatile': True}},
        recommendations=[], profile_updates={}, tool_result=None,
        trace={'volatile': 'not part of the replay artifact'},
    )


def setup_memory(tmp_path):
    return ShortTermMemory(str(tmp_path / 'short.sqlite'))


def persist_pair(memory, result, context, monkeypatch):
    from agent import run_context
    monkeypatch.setattr(run_context, 'current_run', lambda: context)
    token = _current_command.set(Claim(Ledger(), OWNER, COMMAND_ID, TOKEN))
    try:
        marker = command_metadata()['command_marker']
        artifact = command_result_metadata(result, context)['command_result']
    finally:
        _current_command.reset(token)
    saved = memory.add_messages(CID, [
        {'role': 'user', 'content': '合成问题'},
        {'role': 'assistant', 'content': result.message,
         'metadata': {'command_marker': marker, 'command_result': artifact}},
    ], user_id=OWNER)
    return saved, marker, artifact


def test_assistant_and_receipt_commit_together_survive_missing_post_commit_hook(tmp_path, monkeypatch):
    memory = setup_memory(tmp_path)
    result, context = make_result(), Context()
    saved, marker, artifact = persist_pair(memory, result, context, monkeypatch)
    assert saved is True

    # Simulate process exit immediately after add_messages commits: no stage hook runs.
    recovered = memory.read_command_result(CID, OWNER, marker)
    assert recovered == artifact
    payload = recovered['payload']
    assert payload['message'] == result.message
    assert payload['conversation_id'] == CID
    assert payload['personalization_info']['conversation_commit'] == {'status': 'saved', 'saved': True}
    assert 'run' not in payload['personalization_info']
    assert payload['trace'] == result.trace
    encoded = canonical(payload).encode('utf-8')
    assert hashlib.sha256(encoded).hexdigest() == recovered['payload_sha256']
    stored = memory.get_archived_history(CID, user_id=OWNER)
    assert len([item for item in stored if item.get('role') == 'assistant']) == 1
    assert stored[-1]['metadata']['command_result'] == artifact


def test_post_commit_stage_is_idempotent_for_atomically_saved_result(tmp_path, monkeypatch):
    memory = setup_memory(tmp_path)
    result, context = make_result(), Context()
    saved, marker, artifact = persist_pair(memory, result, context, monkeypatch)
    assert saved is True
    result.personalization_info['conversation_commit'] = {'status': 'saved', 'saved': True}
    result.trace = {'new': 'late trace'}

    ledger = Ledger()
    claim = Claim(ledger, OWNER, COMMAND_ID, TOKEN)
    token = _current_command.set(claim)
    from agent import run_context
    monkeypatch.setattr(run_context, 'current_run', lambda: context)
    try:
        stage_current_command_result(SimpleNamespace(short_term_memory=memory), result, context)
    finally:
        _current_command.reset(token)

    assert memory.read_command_result(CID, OWNER, marker) == artifact
    assert memory.get_archived_history(CID, user_id=OWNER)[-1]['metadata']['command_result'] == artifact


def test_archive_transaction_failure_hides_message_and_receipt_together(tmp_path, monkeypatch):
    memory = setup_memory(tmp_path)
    result, context = make_result(), Context()
    _, marker, artifact = persist_pair_preview(memory, result, context, monkeypatch)
    with sqlite3.connect(memory.db_path) as conn:
        conn.execute("CREATE TRIGGER fail_meta BEFORE INSERT ON conversation_meta "
                     "BEGIN SELECT RAISE(ABORT, 'synthetic rollback'); END")
    assert memory.add_messages(CID, [
        {'role': 'user', 'content': '合成问题'},
        {'role': 'assistant', 'content': result.message,
         'metadata': {'command_marker': marker, 'command_result': artifact}},
    ], user_id=OWNER) is False
    assert memory.read_command_result(CID, OWNER, marker) is None
    with sqlite3.connect(memory.db_path) as conn:
        assert conn.execute('SELECT COUNT(*) FROM conversations').fetchone()[0] == 0
        assert conn.execute('SELECT COUNT(*) FROM conversation_meta').fetchone()[0] == 0


def persist_pair_preview(memory, result, context, monkeypatch):
    from agent import run_context
    monkeypatch.setattr(run_context, 'current_run', lambda: context)
    token = _current_command.set(Claim(Ledger(), OWNER, COMMAND_ID, TOKEN))
    try:
        return True, command_metadata()['command_marker'], command_result_metadata(result, context)['command_result']
    finally:
        _current_command.reset(token)

