"""Interrupted command recovery: synthetic SQLite, no business replay or writes."""
from contextlib import closing, contextmanager
from copy import deepcopy
import json
import sqlite3

import pytest

import agent.commands as commands
import agent.run_ownership as ownership
from tests.test_command_archive_read_loop55 import (
    archive, write, read, fingerprint_files, OWNER, KEY, CID, PRIVATE, LIMIT,
)


def statuses(archive, command='interrupted', run='interrupted', epoch='synthetic-epoch'):
    with closing(sqlite3.connect(archive.state)) as conn:
        conn.execute('UPDATE agent_commands SET status=?,result_hash=NULL', (command,))
        conn.execute('UPDATE agent_runs SET status=?,owner_epoch=?', (run, epoch))
        conn.commit()


def owner(monkeypatch, value):
    @contextmanager
    def observed(*args):
        yield value
    monkeypatch.setattr(ownership, 'owner_state', observed)


@pytest.mark.parametrize('command,run', [('interrupted', 'interrupted'), ('claimed', 'interrupted'), ('claimed', 'running')])
def test_saved_answer_is_read_only_and_not_completion(archive, monkeypatch, command, run):
    statuses(archive, command, run)
    owner(monkeypatch, 'exited')
    before = fingerprint_files(archive)
    for _ in range(2):
        result = read()
        assert result['status'] == 'interrupted'
        assert result['completion_verified'] is False
        assert result['saved_response'] == {'message': archive.payload['message'], 'conversation_id': CID}
        assert result['archived'] is (run == 'interrupted')
        assert result['interruption']['business_replayed'] is False
        assert 'result' not in result
        assert PRIVATE not in json.dumps(result)
        result['saved_response']['message'] = 'caller mutation'
    assert fingerprint_files(archive) == before


@pytest.mark.parametrize('count', [100, 1000])
def test_first_answer_survives_long_archive(archive, count):
    statuses(archive)
    write(archive, [archive.message] + [{'role': 'user', 'content': f'synthetic-{i}'} for i in range(count * 2)])
    assert read()['saved_response']['message'] == archive.payload['message']


@pytest.mark.parametrize('state', ['live', 'unknown'])
def test_running_owner_is_not_interrupted(archive, monkeypatch, state):
    statuses(archive, 'claimed', 'running')
    owner(monkeypatch, state)
    result = read()
    assert result['status'] == 'pending'
    assert 'saved_response' not in result


@pytest.mark.parametrize('command,run', [(s, 'interrupted') for s in ['failed', 'cancelled', 'conflicted']] +
                         [('claimed', s) for s in ['failed', 'cancelled', 'conflicted']])
def test_failure_states_do_not_expose_saved_answer(archive, command, run):
    statuses(archive, command, run)
    result = read()
    assert result['status'] in ('failed', 'cancelled', 'conflicted')
    assert 'saved_response' not in result


@pytest.mark.parametrize('epoch', ['', None, 'different-owner'])
def test_epoch_mismatch_keeps_only_interruption(archive, epoch):
    statuses(archive, epoch=epoch)
    result = read()
    assert result['status'] == 'interrupted'
    assert 'saved_response' not in result


def test_both_empty_epochs_are_not_proof(archive):
    statuses(archive, epoch='')
    with closing(sqlite3.connect(archive.state)) as conn:
        conn.execute("UPDATE agent_commands SET owner_epoch=''")
        conn.commit()
    assert 'saved_response' not in read()


@pytest.mark.parametrize('bad', ['no_archive', 'missing_marker', 'duplicate', 'bad_sha', 'bad_body',
                                'wrong_claim', 'wrong_run', 'wrong_conversation', 'non_text', 'empty_text',
                                'foreign_archive_owner', 'result_hash_conflict'])
def test_invalid_receipt_preserves_interrupted_without_answer(archive, bad):
    statuses(archive)
    message = deepcopy(archive.message)
    artifact = message['metadata']['command_result']
    if bad == 'no_archive':
        archive.history.unlink()
    elif bad == 'foreign_archive_owner':
        with closing(sqlite3.connect(archive.history)) as conn:
            conn.execute("UPDATE conversation_meta SET user_id='other'")
            conn.commit()
    elif bad == 'result_hash_conflict':
        with closing(sqlite3.connect(archive.state)) as conn:
            conn.execute("UPDATE agent_commands SET result_hash='bad'")
            conn.commit()
    else:
        if bad == 'missing_marker': message['metadata'].pop('command_marker')
        if bad == 'bad_sha': artifact['payload_sha256'] = 'bad'
        if bad == 'bad_body': message['content'] = 'different'
        if bad == 'wrong_claim': artifact['claim_token'] = 'different'
        if bad == 'wrong_run': artifact['run_id'] = 'different'
        if bad == 'wrong_conversation': artifact['payload']['conversation_id'] = 'different'
        if bad in ('non_text', 'empty_text'):
            artifact['payload']['message'] = message['content'] = [] if bad == 'non_text' else ''
        if bad in ('wrong_conversation', 'non_text', 'empty_text'):
            artifact['payload_sha256'] = commands.fingerprint(artifact['payload'])
        write(archive, [message, message] if bad == 'duplicate' else [message])
    result = read()
    assert result['status'] == 'interrupted'
    assert 'saved_response' not in result
    assert 'result' not in result


@pytest.mark.parametrize('bad', ['json', 'shape', 'metadata', 'oversize', 'database'])
def test_archive_errors_remain_fixed_unavailable(archive, bad):
    statuses(archive)
    if bad == 'json': write(archive, PRIVATE, raw=True)
    elif bad == 'shape': write(archive, [PRIVATE])
    elif bad == 'metadata': write(archive, [{'role': 'assistant', 'metadata': [PRIVATE]}])
    elif bad == 'oversize': write(archive, ' ' * (LIMIT + 1), raw=True)
    else: archive.history.write_bytes(b'not-a-database')
    before = fingerprint_files(archive)
    with pytest.raises(commands.CommandUnavailable) as exc:
        read()
    assert str(exc.value) == str(commands.CommandUnavailable())
    assert PRIVATE not in str(exc.value)
    assert fingerprint_files(archive) == before


def test_other_account_cannot_read(archive):
    statuses(archive)
    assert commands.read_command_status('other-account', KEY) is None


def test_read_only_sql_on_both_databases(archive, monkeypatch):
    statuses(archive)
    original = sqlite3.connect
    statements = []
    denied = {sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE,
              sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DROP_TABLE}
    def connect(*args, **kwargs):
        assert 'mode=ro' in str(args[0])
        conn = original(*args, **kwargs)
        conn.set_authorizer(lambda action, *rest: sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    before = fingerprint_files(archive)
    monkeypatch.setattr(commands.sqlite3, 'connect', connect)
    assert read()['saved_response']['message'] == archive.payload['message']
    assert statements and not any(s.split()[0].upper() in ('INSERT', 'UPDATE', 'DELETE', 'CREATE', 'ALTER', 'COMMIT') for s in statements)
    assert fingerprint_files(archive) == before


def test_uncommitted_answer_never_visible(archive):
    statuses(archive)
    with closing(sqlite3.connect(archive.history)) as writer:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute("UPDATE conversations SET payload='[]'")
        # Recovery sees the committed receipt; it cannot commit/rollback this writer.
        assert read()['saved_response']['message'] == archive.payload['message']
        assert writer.in_transaction
        writer.commit()
    assert 'saved_response' not in read()


def test_cold_process_recovers_without_agent_initialization(archive):
    import os
    from pathlib import Path
    import subprocess
    import sys
    statuses(archive)
    script = '''import json, sys
from pathlib import Path
import agent.commands as c
c.command_read_paths=lambda: (Path(sys.argv[1]),Path(sys.argv[2]))
value=c.read_command_status(sys.argv[3],sys.argv[4])
assert 'agent.core' not in sys.modules
print(json.dumps(value))
'''
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parents[1] / 'src')}
    result = subprocess.run([sys.executable, '-c', script, str(archive.state), str(archive.history), OWNER, KEY],
                            env=env, check=True, capture_output=True, text=True, encoding='utf-8')
    assert json.loads(result.stdout)['saved_response']['message'] == archive.payload['message']
