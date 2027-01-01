"""Read-only recovery over real isolated journal/STM, never a new agent turn."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

import agent.commands as commands
from agent.commands import CommandLedger, CommandUnavailable, fingerprint, read_command_status
from agent.routing.demand import DialogueStateStore
from server.errors import APIError
from server.router import RouterRegistry
from server.routers.chat import register_chat_routes
from tests.test_experience_chat_entry_20261028 import chat
from tests.test_itinerary_map_entry_20261029 import itinerary_chat
from tests.test_structured_itinerary_loop6 import proposal, set_generator
from tests.test_command_receipts_loop8 import KEY, MESSAGE, start, edit_archive


@pytest.fixture
def recovery(itinerary_chat, monkeypatch):
    agent, provider, calls, result = start(itinerary_chat)
    paths = (agent._dialogue_store.path, agent.short_term_memory.db_path)
    monkeypatch.setattr(commands, 'command_read_paths', lambda: paths)
    return agent, provider, calls, result


def test_completed_read_preserves_exact_original_maps_and_does_not_mutate_receipt(recovery, monkeypatch):
    agent, provider, calls, first = recovery
    ledger = CommandLedger(agent._dialogue_store)
    before = ledger.get('synthetic-a', KEY)
    provider.requests.clear()
    monkeypatch.setattr(CommandLedger, 'complete', lambda *a: pytest.fail('GET changed a command receipt'))
    original = sqlite3.connect
    write_actions = {sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_ALTER_TABLE}
    statements = []
    def connect(*a, **kw):
        conn = original(*a, **kw)
        conn.set_authorizer(lambda action, *args: sqlite3.SQLITE_DENY if action in write_actions else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    with monkeypatch.context() as patch:
        patch.setattr(commands.sqlite3, 'connect', connect)
        result = read_command_status('synthetic-a', KEY)
    assert result['status'] == 'waiting_user' and result['receipt_pending'] is False
    assert result['result']['tool_result'] == first.tool_result
    assert result['result']['personalization']['run'] == first.personalization_info['run']
    assert ledger.get('synthetic-a', KEY) == before
    assert len(calls) == 1 and not provider.requests
    assert not any(s.lstrip().split(' ', 1)[0].upper() in ('INSERT', 'UPDATE', 'DELETE', 'CREATE', 'ALTER') for s in statements)


def test_staged_terminal_artifact_is_readable_without_completing_ledger(itinerary_chat, monkeypatch):
    agent, _, _, _ = itinerary_chat
    set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (agent._dialogue_store.path, agent.short_term_memory.db_path))
    monkeypatch.setattr(CommandLedger, 'complete', lambda *a: (_ for _ in ()).throw(CommandUnavailable()))
    with pytest.raises(CommandUnavailable):
        agent.chat_enhanced('synthetic-a', MESSAGE, start_new=True, command_id=KEY)
    # Preserve legacy missing-receipt recovery independently of new atomic sealing.
    with sqlite3.connect(agent._dialogue_store.path) as conn:
        conn.execute("UPDATE agent_commands SET status='claimed',result_hash=NULL WHERE user_id=? AND command_id=?", ('synthetic-a',KEY))
    before = CommandLedger(agent._dialogue_store).get('synthetic-a', KEY)
    assert before['status'] == 'claimed'
    result = read_command_status('synthetic-a', KEY)
    assert result['status'] == 'waiting_user' and result['receipt_pending']
    assert CommandLedger(agent._dialogue_store).get('synthetic-a', KEY) == before


@pytest.mark.parametrize('state', ['claimed', 'failed', 'cancelled', 'conflicted'])
def test_unfinished_or_terminal_failure_is_never_presented_as_active_worker(tmp_path, monkeypatch, state):
    store = DialogueStateStore(tmp_path / 'state.db')
    ledger = CommandLedger(store)
    row, _ = ledger.claim('synthetic-a', KEY, fingerprint({'synthetic': True}))
    if state != 'claimed':
        with sqlite3.connect(store.path) as conn:
            conn.execute('UPDATE agent_commands SET status=?', (state,))
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (store.path, tmp_path / 'missing-stm.db'))
    result = read_command_status('synthetic-a', KEY)
    assert result == {'schema_version': 1, 'status': 'pending' if state == 'claimed' else state, 'conversation_id': None}
    assert not (tmp_path / 'missing-stm.db').exists()
    assert read_command_status('synthetic-b', KEY) is None


def test_unknown_and_old_schema_do_not_create_or_migrate_storage(tmp_path, monkeypatch):
    state = tmp_path / 'absent-parent/state.db'
    archive = tmp_path / 'absent-parent/short.db'
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (state, archive))
    assert read_command_status('synthetic-a', KEY) is None and not state.parent.exists()
    state.parent.mkdir()
    with sqlite3.connect(state) as conn: conn.execute('CREATE TABLE old_state(value TEXT)')
    before = state.read_bytes()
    assert read_command_status('synthetic-a', KEY) is None
    assert state.read_bytes() == before and not archive.exists()


@pytest.mark.parametrize('kind', ['deleted', 'hash', 'body', 'marker', 'schema_bool', 'journal_status'])
def test_unavailable_or_corrupt_artifacts_do_not_return_a_result(recovery, kind):
    agent, provider, calls, first = recovery
    if kind == 'deleted': agent.short_term_memory.delete_conversation(first.conversation_id)
    elif kind == 'journal_status':
        with sqlite3.connect(agent._dialogue_store.path) as conn:
            conn.execute("UPDATE agent_runs SET status='partial'")
    else:
        def change(items):
            artifact = items[-1]['metadata']['command_result']
            if kind == 'hash': artifact['payload_sha256'] = '0' * 64
            elif kind == 'body': items[-1]['content'] = 'different persisted body'
            elif kind == 'marker': artifact['claim_token'] = 'wrong'
            else: artifact['schema_version'] = True
        edit_archive(agent, first.conversation_id, change)
    result = read_command_status('synthetic-a', KEY)
    assert result['status'] == 'unavailable' and 'result' not in result
    assert len(calls) == 1


def test_private_path_and_credential_diagnostics_are_not_projected(recovery):
    agent, _, _, first = recovery
    # Simulate a legitimate old public response with an internal report path;
    # update both hashes to preserve provenance, then inspect the new projection.
    def add(items):
        value = items[-1]['metadata']['command_result']
        value['payload']['personalization_info']['html_report_path'] = 'D:/private/report.html'
        value['payload']['personalization_info']['html_report_url'] = '/api/reports/by-user/synthetic/2026/11/report.html'
        value['payload']['personalization_info']['debug'] = {'api_key': 'synthetic-hidden'}
        value['payload_sha256'] = fingerprint(value['payload'])
    edit_archive(agent, first.conversation_id, add)
    archive = agent.short_term_memory.get_conversation_history(first.conversation_id)
    with sqlite3.connect(agent.short_term_memory.db_path) as conn:
        value = json.loads(conn.execute('SELECT payload FROM conversations WHERE conversation_id=?', (first.conversation_id,)).fetchone()[0])[-1]['metadata']['command_result']
    with sqlite3.connect(agent._dialogue_store.path) as conn: conn.execute('UPDATE agent_commands SET result_hash=?', (value['payload_sha256'],))
    result = read_command_status('synthetic-a', KEY)
    encoded = json.dumps(result)
    assert 'D:/private' not in encoded and 'synthetic-hidden' not in encoded
    assert result['result']['personalization']['html_report_url'].startswith('/api/reports/')


def test_partial_delivery_is_readable_as_partial(itinerary_chat, monkeypatch):
    agent, _, _, _ = itinerary_chat
    set_generator(agent, lambda text: proposal(names=('西湖博物馆', '断桥')))
    first = agent.chat_enhanced('synthetic-a', '杭州两日游', start_new=True, command_id=KEY)
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (agent._dialogue_store.path, agent.short_term_memory.db_path))
    assert read_command_status('synthetic-a', KEY)['status'] == 'partial'


def test_live_run_is_only_pending_without_starting_another_operation(itinerary_chat, monkeypatch):
    agent, provider, _, _ = itinerary_chat
    entered, release = Event(), Event()
    calls = []
    def generate(text):
        calls.append(text); entered.set()
        assert release.wait(timeout=5)
        return proposal(names=('西湖博物馆', '断桥'))
    set_generator(agent, generate)
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (agent._dialogue_store.path, agent.short_term_memory.db_path))
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(agent.chat_enhanced, 'synthetic-a', MESSAGE, start_new=True, command_id=KEY)
        try:
            assert entered.wait(timeout=3)
            value = read_command_status('synthetic-a', KEY)
            assert value['status'] == 'pending' and value['conversation_id'] and 'result' not in value
            assert len(calls) == 1 and not provider.requests
        finally: release.set()
        first.result(timeout=8)


def test_import_and_missing_status_read_never_import_core_or_create_data(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'), PYTHONDONTWRITEBYTECODE='1')
    code = ("import sys; from pathlib import Path; import agent.commands as c; "
            "c.command_read_paths=lambda:(Path('missing/state.db'),Path('missing/short.db')); "
            "assert c.read_command_status('synthetic','"+KEY+"') is None; "
            "assert 'agent.core' not in sys.modules and 'main' not in sys.modules; print('readonly')")
    result = subprocess.run([sys.executable, '-c', code], cwd=tmp_path, env=env, text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'readonly' and list(tmp_path.iterdir()) == []


def test_status_http_requires_owner_and_never_accesses_handler_agent(recovery):
    registry = RouterRegistry(); register_chat_routes(registry)
    class Handler:
        current_user = {'user_id': 'synthetic-a'}
        path = '/api/chat/commands/' + KEY
        @property
        def agent(self): pytest.fail('status read initialized GreenAgent')
        def send_json(self, value): self.response = value
    route = registry.find('GET', Handler.path)
    assert route.auth_required
    handler = Handler(); route.handler(handler)
    assert handler.response['status'] == 'waiting_user'
    for uid, code in [('synthetic-b', 'NOT_FOUND'), (None, 'UNAUTHORIZED')]:
        handler.current_user = {'user_id': uid}
        with pytest.raises(APIError) as error: route.handler(handler)
        assert error.value.code == code
    handler.current_user = {'user_id': 'synthetic-a'}; handler.path = '/api/chat/commands/bad'
    with pytest.raises(APIError) as error: route.handler(handler)
    assert error.value.code == 'BAD_REQUEST'


def test_corrupt_database_is_a_fixed_503_without_path_or_sql(tmp_path, monkeypatch):
    path = tmp_path / 'private-name.db'; path.write_text('not sqlite')
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (path, tmp_path / 'short.db'))
    registry = RouterRegistry(); register_chat_routes(registry)
    handler = SimpleNamespace(current_user={'user_id': 'synthetic-a'}, path='/api/chat/commands/' + KEY)
    with pytest.raises(APIError) as error: registry.find('GET', handler.path).handler(handler)
    assert error.value.status == 503 and 'private-name' not in str(error.value)
