"""Cold recovery over synthetic long/corrupt archives, without business replay."""
from contextlib import closing
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

import agent.commands as commands

KEY = 'c' * 32
OWNER = 'synthetic-loop55'
CID = 'chat-loop55'
RID = 'run-loop55'
LIMIT = 16 * 1024 * 1024  # Existing history display/STM contract.
PRIVATE = 'synthetic-private-archive-value'


@pytest.fixture
def archive(tmp_path, monkeypatch):
    state, history = tmp_path / 'state.db', tmp_path / 'short.db'
    marker = {'command_id': KEY, 'claim_token': 'synthetic-claim', 'run_id': RID}
    payload = {'message': '已保存的合成回答', 'conversation_id': CID,
               'personalization_info': {'html_report_url': '/api/reports/synthetic.html',
                                        'html_report_path': PRIVATE},
               'tool_result': {'routes': [{'name': '合成公交'}]}}
    artifact = {'schema_version': 1, **marker, 'payload': payload,
                'payload_sha256': commands.fingerprint(payload)}
    message = {'role': 'assistant', 'content': payload['message'],
               'metadata': {'command_marker': marker, 'command_result': artifact}}
    with closing(sqlite3.connect(state)) as conn:
        conn.executescript('''CREATE TABLE agent_commands (
            user_id TEXT, command_id TEXT, request_hash TEXT, claim_token TEXT,
            owner_epoch TEXT, status TEXT, conversation_id TEXT, run_id TEXT,
            result_hash TEXT, error_code TEXT);
            CREATE TABLE agent_runs (run_id TEXT, user_id TEXT, conversation_id TEXT,
            owner_epoch TEXT, status TEXT, budget_json TEXT);''')
        conn.execute('INSERT INTO agent_commands VALUES(?,?,?,?,?,?,?,?,?,?)',
                     (OWNER, KEY, 'synthetic-request', marker['claim_token'], 'synthetic-epoch',
                      'done', CID, RID, artifact['payload_sha256'], None))
        conn.execute('INSERT INTO agent_runs VALUES(?,?,?,?,?,?)',
                     (RID, OWNER, CID, 'synthetic-epoch', 'done', '{}'))
        conn.commit()
    with closing(sqlite3.connect(history)) as conn:
        conn.executescript('''CREATE TABLE conversations (conversation_id TEXT, payload TEXT);
            CREATE TABLE conversation_meta (conversation_id TEXT, user_id TEXT);''')
        conn.execute('INSERT INTO conversations VALUES(?,?)', (CID, json.dumps([message], ensure_ascii=False)))
        conn.execute('INSERT INTO conversation_meta VALUES(?,?)', (CID, OWNER))
        conn.commit()
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (state, history))
    return SimpleNamespace(state=state, history=history, message=message, artifact=artifact,
                           marker=marker, payload=payload)


def write(archive, value, *, raw=False):
    with closing(sqlite3.connect(archive.history)) as conn:
        conn.execute('UPDATE conversations SET payload=?', (value if raw else json.dumps(value, ensure_ascii=False),))
        conn.commit()


def read():
    return commands.read_command_status(OWNER, KEY)


def fingerprint_files(archive):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (archive.state, archive.history)}


def assert_unavailable_error():
    with pytest.raises(commands.CommandUnavailable) as error:
        read()
    assert str(error.value) == str(commands.CommandUnavailable())
    assert PRIVATE not in str(error.value)


def test_non_object_message_is_fixed_error(archive):
    write(archive, [PRIVATE])
    before = fingerprint_files(archive)
    assert_unavailable_error()
    assert fingerprint_files(archive) == before


def test_non_object_assistant_metadata_is_fixed_error(archive):
    write(archive, [{'role': 'assistant', 'metadata': [PRIVATE]}])
    assert_unavailable_error()


def test_over_limit_not_passed_to_json_decoder(archive, monkeypatch):
    write(archive, json.dumps([archive.message]) + ' ' * LIMIT, raw=True)
    original = json.loads
    decoded = []
    def checked(value, *args, **kwargs):
        if isinstance(value, str) and len(value.encode('utf-8')) > LIMIT:
            decoded.append(True)
            pytest.fail('oversized archive reached decoder')
        return original(value, *args, **kwargs)
    monkeypatch.setattr(commands.json, 'loads', checked)
    assert_unavailable_error()
    assert decoded == []


@pytest.mark.parametrize('run_status', ['done', 'partial', 'waiting_user'])
@pytest.mark.parametrize('receipt_status', ['claimed', 'sealed'])
def test_terminal_contract_and_pending_receipt_preserved(archive, run_status, receipt_status):
    with closing(sqlite3.connect(archive.state)) as conn:
        conn.execute('UPDATE agent_runs SET status=?', (run_status,))
        conn.execute('UPDATE agent_commands SET status=?', ('claimed' if receipt_status == 'claimed' else run_status,))
        conn.commit()
    before = fingerprint_files(archive)
    result = read()
    assert result['status'] == run_status
    assert result['receipt_pending'] is (receipt_status == 'claimed')
    assert result['result']['message'] == archive.payload['message']
    assert result['result']['tool_result'] == archive.payload['tool_result']
    assert result['result']['personalization']['html_report_url'].startswith('/api/reports/')
    assert PRIVATE not in json.dumps(result)
    result['result']['tool_result']['routes'].clear()
    assert read()['result']['tool_result']['routes'] == archive.payload['tool_result']['routes']
    assert fingerprint_files(archive) == before


@pytest.mark.parametrize('rounds', [100, 1000])
def test_first_turn_result_survives_long_archive(archive, rounds):
    messages = [archive.message]
    for index in range(rounds):
        messages.extend([{'role': 'user', 'content': f'合成后续{index}'},
                         {'role': 'assistant', 'content': '后续回答', 'metadata': None}])
    write(archive, messages)
    before = fingerprint_files(archive)
    assert read()['result']['message'] == archive.payload['message']
    assert fingerprint_files(archive) == before


@pytest.mark.parametrize('extra', [0, 1])
def test_exact_utf8_capacity_boundary(archive, extra):
    raw = json.dumps([{'role': 'user', 'content': '绿色出行' * 12}, archive.message], ensure_ascii=False)
    raw += ' ' * (LIMIT - len(raw.encode('utf-8')) + extra)
    assert len(raw.encode('utf-8')) == LIMIT + extra
    assert len(raw) < LIMIT
    write(archive, raw, raw=True)
    if extra:
        assert_unavailable_error()
    else:
        assert read()['status'] == 'done'


@pytest.mark.parametrize('value', [None, {}, PRIVATE, 1, [None], [1], [True], [[]]])
def test_invalid_archive_shapes_are_fixed_errors(archive, value):
    write(archive, value)
    assert_unavailable_error()


@pytest.mark.parametrize('metadata', [PRIVATE, 7, [], [1], True])
def test_metadata_types_are_not_silently_skipped(archive, metadata):
    write(archive, [{'role': 'assistant', 'metadata': metadata}, archive.message])
    assert_unavailable_error()


@pytest.mark.parametrize('raw', ['{broken-' + PRIVATE, '[' * 1500 + '0' + ']' * 1500])
def test_bad_or_deep_json_is_fixed_error(archive, raw):
    write(archive, raw, raw=True)
    assert_unavailable_error()


def test_blob_is_not_accepted_as_text_archive(archive):
    write(archive, sqlite3.Binary(json.dumps([archive.message]).encode('utf-8')), raw=True)
    assert_unavailable_error()


@pytest.mark.parametrize('value', [None, [], PRIVATE, 2, {'payload': []}, {'payload': PRIVATE}])
def test_payload_verifier_rejects_non_objects(archive, value):
    artifact = deepcopy(archive.artifact)
    if isinstance(value, dict):
        artifact.update(value)
    else:
        artifact = value
    record = {**archive.marker, 'result_hash': archive.artifact['payload_sha256'], 'conversation_id': CID}
    with pytest.raises(commands.CommandConflict):
        commands._verify_payload(artifact, record)


def test_deep_result_verifier_is_fixed_conflict(archive):
    nested = {}
    for _ in range(1500):
        nested = {'nested': nested}
    artifact = {**archive.artifact, 'payload': nested}
    record = {**archive.marker, 'result_hash': None, 'conversation_id': CID}
    with pytest.raises(commands.CommandConflict):
        commands._verify_payload(artifact, record)


def test_non_object_artifact_payload_never_returns_result(archive):
    message = deepcopy(archive.message)
    artifact = message['metadata']['command_result']
    artifact['payload'] = []
    artifact['payload_sha256'] = commands.fingerprint([])
    with closing(sqlite3.connect(archive.state)) as conn:
        conn.execute('UPDATE agent_commands SET result_hash=?', (artifact['payload_sha256'],)); conn.commit()
    write(archive, [message])
    result = read()
    assert result['status'] == 'unavailable' and 'result' not in result


@pytest.mark.parametrize('count', [0, 2])
def test_marker_must_be_unique(archive, count):
    write(archive, [archive.message] * count)
    result = read()
    assert result['status'] == 'unavailable' and 'result' not in result


def test_foreign_and_unknown_do_not_decode_owned_corruption(archive, monkeypatch):
    write(archive, '[' * 1500, raw=True)
    monkeypatch.setattr(commands.json, 'loads', lambda *a, **k: pytest.fail('foreign archive decoded'))
    before = fingerprint_files(archive)
    assert commands.read_command_status('synthetic-foreign', KEY) is None
    assert commands.read_command_status(OWNER, 'd' * 32) is None
    assert fingerprint_files(archive) == before


def test_sql_is_readonly_and_size_guarded(archive, monkeypatch):
    original, statements = sqlite3.connect, []
    denied = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
              sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_ALTER_TABLE}
    def connection(*args, **kwargs):
        conn = original(*args, **kwargs)
        conn.set_authorizer(lambda action, *rest: sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    monkeypatch.setattr(commands.sqlite3, 'connect', connection)
    assert read()['status'] == 'done'
    archive_queries = [s for s in statements if 'FROM conversations' in s]
    assert len(archive_queries) == 1
    assert 'CASE' in archive_queries[0] and 'CAST(c.payload AS BLOB)' in archive_queries[0]


def test_corrupt_database_is_fixed_error(archive):
    archive.history.write_bytes(b'not-sqlite-' + PRIVATE.encode('ascii'))
    assert_unavailable_error()


def test_missing_database_does_not_create_or_replay(archive):
    archive.history.unlink()
    result = read()
    assert result['status'] == 'unavailable' and 'result' not in result
    assert not archive.history.exists()


def test_cold_process_reads_first_result_without_agent_or_writes(archive):
    messages = [archive.message] + [{'role': 'user', 'content': f'合成后续{i}'} for i in range(2000)]
    write(archive, messages)
    before = fingerprint_files(archive)
    code = '''import sys,sqlite3
from pathlib import Path
import agent.commands as commands
def audit(event,args):
 if event in ('socket.connect','socket.getaddrinfo','subprocess.Popen'):
  raise AssertionError('cold recovery attempted external work')
 if event=='sqlite3.connect':
  assert 'mode=ro' in str(args[0])
sys.addaudithook(audit)
commands.command_read_paths=lambda:(Path(sys.argv[1]),Path(sys.argv[2]))
value=commands.read_command_status('synthetic-loop55','c'*32)
assert value['status']=='done' and value['result']['message']=='已保存的合成回答'
assert 'agent.core' not in sys.modules and 'main' not in sys.modules
print('cold-owned-recovery')
'''
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    result = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(archive.state), str(archive.history)],
                            cwd=archive.state.parent, env=env, text=True, capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'cold-owned-recovery'
    assert fingerprint_files(archive) == before


def test_invalid_metadata_maps_to_fixed_http_503_without_agent(archive):
    from server.errors import APIError
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    write(archive, [{'role': 'assistant', 'metadata': [PRIVATE]}])
    registry = RouterRegistry()
    register_chat_routes(registry)
    class Handler:
        current_user = {'user_id': OWNER}
        path = '/api/chat/commands/' + KEY
        @property
        def agent(self): pytest.fail('cold recovery initialized agent')
        def send_json(self, value): pytest.fail('corrupt archive published success')
    handler = Handler()
    route = registry.find('GET', handler.path)
    assert route.auth_required
    with pytest.raises(APIError) as error:
        route.handler(handler)
    assert error.value.status == 503 and PRIVATE not in str(error.value)
