"""Synthetic SQLite + real STM replay checks; no provider or live agent startup."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import permutations
import sqlite3
from threading import Event

import pytest

from agent import commands
from agent.commands import Claim, CommandConflict, CommandLedger, fingerprint
from agent.routing.demand import DialogueStateStore
from agent.run_journal import OWNER_EPOCH, RunJournal
from memory.short_term import ShortTermMemory


USER = 'synthetic-loop81'
CID = 'synthetic-conversation-loop81'
RID = 'synthetic-run-loop81'
KEY = '8' * 32
REQUEST = fingerprint({'synthetic': 'loop81'})
NORMAL = ('done', 'partial', 'waiting_user')
CHANNELS = ('get', 'post', 'complete')


class ReplayAgent:
    def __init__(self, store, memory):
        self._dialogue_store = store
        self.short_term_memory = memory
        self.executions = 0

    @commands.idempotent_agent_command
    def chat_enhanced(self, user_id, message, conversation_id=None,
                      command_id=None, command_fingerprint=None, on_delta=None):
        self.executions += 1
        raise AssertionError('A saved synthetic command must never execute business again')


@dataclass
class Case:
    store: object
    memory: object
    ledger: object
    claim: object
    agent: object
    payload: dict
    digest: str

    def post(self, on_delta=None):
        return self.agent.chat_enhanced(
            USER, 'synthetic retry', conversation_id=CID, command_id=KEY,
            command_fingerprint=REQUEST, on_delta=on_delta)

    def rows(self):
        # Compare every column, including timestamps, and the persisted archive.
        with sqlite3.connect(self.store.path) as conn:
            commands_rows = conn.execute('SELECT * FROM agent_commands ORDER BY user_id,command_id').fetchall()
            runs = conn.execute('SELECT * FROM agent_runs ORDER BY run_id').fetchall()
        with sqlite3.connect(self.memory.db_path) as conn:
            archive = conn.execute('SELECT * FROM conversations ORDER BY conversation_id').fetchall()
            owners = conn.execute('SELECT * FROM conversation_meta ORDER BY conversation_id').fetchall()
        return commands_rows, runs, archive, owners

    def change(self, table, **values):
        assert table in ('agent_commands', 'agent_runs')
        assert set(values) <= {'status', 'owner_epoch', 'result_hash', 'request_hash',
                               'run_id', 'conversation_id', 'user_id', 'claim_token'}
        with sqlite3.connect(self.store.path) as conn:
            conn.execute('UPDATE ' + table + ' SET ' + ','.join(key + '=?' for key in values),
                         tuple(values.values()))


@pytest.fixture
def make_case(tmp_path, monkeypatch):
    def create(status='done', claimed=False, old_epoch=False):
        store = DialogueStateStore(tmp_path / 'state.db')
        ledger = CommandLedger(store)
        row, won = ledger.claim(USER, KEY, REQUEST)
        assert won
        claim = Claim(ledger, USER, KEY, row['claim_token'])
        journal = RunJournal(store)
        journal.start(RID, USER, CID)
        ledger.bind(claim, RID, CID)
        memory = ShortTermMemory(db_path=str(tmp_path / 'short.db'))
        payload = {'message': '合成测试：已保存的答复', 'conversation_id': CID,
                   'intent': 'KNOWLEDGE_QUERY', 'personalization_info': {},
                   'tool_result': {'synthetic': True}}
        digest = fingerprint(payload)
        marker = {'command_id': KEY, 'claim_token': claim.token, 'run_id': RID}
        artifact = {'schema_version': 1, **marker, 'payload': payload, 'payload_sha256': digest}
        assert memory.add_messages(CID, [{'role': 'assistant', 'content': payload['message'],
                                         'metadata': {'command_marker': marker}}], user_id=USER)
        assert memory.attach_command_result(CID, USER, artifact)
        row = ledger.get(USER, KEY)
        seal = {key: row[key] for key in ('user_id', 'command_id', 'claim_token',
                'request_hash', 'owner_epoch', 'run_id', 'conversation_id')}
        seal['result_hash'] = digest
        journal.finish(RID, USER, CID, status=status, budget={}, command=None if claimed else seal)
        # A cold STM instance proves replay reads the actual persisted archive.
        cold_memory = ShortTermMemory(db_path=str(memory.db_path))
        case = Case(store, cold_memory, ledger, claim,
                    ReplayAgent(store, cold_memory), payload, digest)
        if old_epoch:
            assert 'legacy-loop81-owner' != OWNER_EPOCH
            case.change('agent_commands', owner_epoch='legacy-loop81-owner')
            case.change('agent_runs', owner_epoch='legacy-loop81-owner')
        monkeypatch.setattr(commands, 'command_read_paths', lambda: (store.path, cold_memory.db_path))
        return case
    return create


def assert_rejected(case, channel, get_status='unavailable'):
    before = case.rows()
    emitted = []
    if channel == 'get':
        response = commands.read_command_status(USER, KEY)
        assert response['status'] == get_status
        assert 'result' not in response and 'saved_response' not in response
        assert case.payload['message'] not in str(response)
    elif channel == 'post':
        with pytest.raises(CommandConflict):
            case.post(on_delta=emitted.append)
    else:
        with pytest.raises(CommandConflict):
            case.ledger.complete(case.claim, case.digest)
    assert emitted == []
    assert case.agent.executions == 0
    assert case.rows() == before


@pytest.mark.parametrize('status', NORMAL)
@pytest.mark.parametrize('claimed', [False, True], ids=['sealed', 'legacy-claimed'])
@pytest.mark.parametrize('old_epoch', [False, True], ids=['current-owner', 'old-equal-owner'])
def test_valid_terminal_read_and_decorated_replay(make_case, status, claimed, old_epoch):
    case = make_case(status, claimed, old_epoch)
    before = case.rows()
    result = commands.read_command_status(USER, KEY)
    assert result['status'] == status
    assert result['receipt_pending'] is claimed
    assert result['result']['message'] == case.payload['message']
    assert case.rows() == before  # GET never repairs even a legacy claimed receipt.
    emitted = []
    replay = case.post(on_delta=emitted.append)
    assert replay.message == case.payload['message']
    assert replay.tool_result == case.payload['tool_result']
    assert emitted == [case.payload['message']]
    assert replay.personalization_info['command'] == {
        'command_id': KEY, 'run_id': RID, 'status': status, 'replayed': True}
    assert replay.personalization_info['run']['status'] == status
    record = case.ledger.get(USER, KEY)
    assert record['status'] == status and record['result_hash'] == case.digest
    assert record['owner_epoch'] == ('legacy-loop81-owner' if old_epoch else OWNER_EPOCH)
    assert case.rows()[1:] == before[1:]
    if not claimed:
        assert case.rows() == before
    sealed = case.rows()
    assert case.ledger.complete(case.claim, case.digest) == status  # Old 2-argument API.
    assert case.post().message == case.payload['message']
    assert case.rows() == sealed and case.agent.executions == 0


@pytest.mark.parametrize('status', NORMAL)
def test_already_sealed_complete_and_post_do_not_update(make_case, status):
    case = make_case(status)
    with sqlite3.connect(case.store.path) as conn:
        conn.execute("CREATE TRIGGER forbid_repeat BEFORE UPDATE ON agent_commands "
                     "BEGIN SELECT RAISE(ABORT,'sealed command updated'); END")
    before = case.rows()
    assert case.ledger.complete(case.claim, case.digest) == status
    assert case.post().message == case.payload['message']
    assert case.rows() == before


@pytest.mark.parametrize('command_status,run_status', list(permutations(NORMAL, 2)))
@pytest.mark.parametrize('channel', CHANNELS)
def test_conflicting_normal_terminals_cannot_publish_or_repair(make_case, command_status, run_status, channel):
    case = make_case(command_status)
    case.change('agent_runs', status=run_status)
    assert_rejected(case, channel)


@pytest.mark.parametrize('command_epoch,run_epoch', [
    ('other-loop81-owner', OWNER_EPOCH), (OWNER_EPOCH, 'other-loop81-owner'),
    ('', OWNER_EPOCH), (OWNER_EPOCH, ''), ('', '')],
    ids=['command-other', 'run-other', 'command-empty', 'run-empty', 'both-empty'])
@pytest.mark.parametrize('claimed', [False, True], ids=['sealed', 'legacy-claimed'])
@pytest.mark.parametrize('channel', CHANNELS)
def test_missing_or_different_owner_never_replays(make_case, command_epoch, run_epoch, claimed, channel):
    case = make_case(claimed=claimed)
    case.change('agent_commands', owner_epoch=command_epoch)
    case.change('agent_runs', owner_epoch=run_epoch)
    assert_rejected(case, channel)


@pytest.mark.parametrize('status', NORMAL)
@pytest.mark.parametrize('channel', CHANNELS)
def test_sealed_command_without_digest_is_not_legacy_claimed(make_case, status, channel):
    case = make_case(status)
    case.change('agent_commands', result_hash=None)
    assert_rejected(case, channel)


@pytest.mark.parametrize('channel', CHANNELS)
def test_stored_digest_disagrees_with_actual_archive(make_case, channel):
    case = make_case()
    case.change('agent_commands', result_hash='f' * 64)
    assert_rejected(case, channel)


@pytest.mark.parametrize('bad_digest', [None, '', 'bad', 'A' * 64, 'a' * 63, 'a' * 65, 81])
@pytest.mark.parametrize('claimed', [False, True], ids=['sealed', 'legacy-claimed'])
def test_complete_rejects_invalid_digest_argument_without_writing(make_case, bad_digest, claimed):
    case = make_case(claimed=claimed)
    before = case.rows()
    with pytest.raises(CommandConflict):
        case.ledger.complete(case.claim, bad_digest)
    assert case.rows() == before


@pytest.mark.parametrize('channel', CHANNELS)
def test_missing_bound_run_cannot_publish(make_case, channel):
    case = make_case()
    with sqlite3.connect(case.store.path) as conn:
        conn.execute('DELETE FROM agent_runs')
    assert_rejected(case, channel)


@pytest.mark.parametrize('run_status,get_status', [('running', 'pending'),
                                                 ('failed', 'failed'), ('cancelled', 'cancelled')])
@pytest.mark.parametrize('channel', CHANNELS)
def test_non_successful_run_preserves_existing_read_semantics(make_case, run_status, get_status, channel):
    case = make_case()
    case.change('agent_runs', status=run_status)
    assert_rejected(case, channel, get_status=get_status)


@pytest.mark.parametrize('table,field', [('agent_runs', 'user_id'),
                                       ('agent_runs', 'conversation_id'),
                                       ('agent_commands', 'conversation_id')])
@pytest.mark.parametrize('channel', CHANNELS)
def test_different_user_or_conversation_cannot_supply_result(make_case, table, field, channel):
    case = make_case()
    case.change(table, **{field: 'other-synthetic-loop81'})
    assert_rejected(case, channel)


def test_get_other_user_cannot_discover_receipt(make_case):
    case = make_case()
    before = case.rows()
    assert commands.read_command_status('other-synthetic-loop81', KEY) is None
    assert case.rows() == before


@pytest.mark.parametrize('drift', ['both-epochs', 'both-terminals', 'request-hash', 'run-binding'])
@pytest.mark.parametrize('claimed', [False, True], ids=['sealed', 'legacy-claimed'])
def test_post_rechecks_verified_binding_before_emitting_body(make_case, monkeypatch, drift, claimed):
    case = make_case(claimed=claimed)
    verify = commands._verified_result
    changed = []

    def verify_then_drift(*args, **kwargs):
        verified = verify(*args, **kwargs)
        with sqlite3.connect(case.store.path) as conn:
            if drift == 'both-epochs':
                conn.execute("UPDATE agent_commands SET owner_epoch='new-synthetic-owner'")
                conn.execute("UPDATE agent_runs SET owner_epoch='new-synthetic-owner'")
            elif drift == 'both-terminals':
                conn.execute("UPDATE agent_commands SET status='partial'")
                conn.execute("UPDATE agent_runs SET status='partial'")
            elif drift == 'request-hash':
                conn.execute('UPDATE agent_commands SET request_hash=?', ('e' * 64,))
            else:
                conn.execute("UPDATE agent_commands SET run_id='replacement-synthetic-run'")
                conn.execute("UPDATE agent_runs SET run_id='replacement-synthetic-run'")
        changed.append(case.rows())
        return verified

    monkeypatch.setattr(commands, '_verified_result', verify_then_drift)
    emitted = []
    with pytest.raises(CommandConflict):
        case.post(on_delta=emitted.append)
    assert len(changed) == 1
    assert case.rows() == changed[0]
    assert emitted == [] and case.agent.executions == 0


@pytest.mark.parametrize('status', NORMAL)
def test_verified_sealed_receipt_cannot_be_downgraded_to_claimed(make_case, monkeypatch, status):
    case = make_case(status)
    verify = commands._verified_result
    changed = []

    def verify_then_downgrade(*args, **kwargs):
        verified = verify(*args, **kwargs)
        case.change('agent_commands', status='claimed', result_hash=None)
        changed.append(case.rows())
        return verified

    monkeypatch.setattr(commands, '_verified_result', verify_then_downgrade)
    emitted = []
    with pytest.raises(CommandConflict):
        case.post(on_delta=emitted.append)
    assert len(changed) == 1 and case.rows() == changed[0]
    assert emitted == [] and case.agent.executions == 0


@pytest.mark.parametrize('status', NORMAL)
def test_concurrent_legal_claim_completion_still_replays(make_case, monkeypatch, status):
    case = make_case(status, claimed=True)
    verify = commands._verified_result
    sealed = []

    def verify_then_complete(*args, **kwargs):
        verified = verify(*args, **kwargs)
        assert case.ledger.complete(case.claim, case.digest) == status
        sealed.append(case.rows())
        return verified

    monkeypatch.setattr(commands, '_verified_result', verify_then_complete)
    result = case.post()
    assert result.message == case.payload['message']
    assert result.personalization_info['command']['status'] == status
    assert case.rows() == sealed[0] and case.agent.executions == 0


@pytest.mark.parametrize('drift', ['run-terminal', 'command-terminal', 'run-epoch', 'command-epoch'])
def test_complete_rereads_after_real_write_lock_wait(make_case, monkeypatch, drift):
    case = make_case()
    waiting = Event()
    connection = case.ledger.connection

    @contextmanager
    def traced_connection():
        with connection() as conn:
            conn.set_trace_callback(lambda sql: waiting.set() if sql == 'BEGIN IMMEDIATE' else None)
            yield conn

    monkeypatch.setattr(case.ledger, 'connection', traced_connection)
    with sqlite3.connect(case.store.path) as blocker:
        blocker.execute('BEGIN IMMEDIATE')
        table = 'agent_runs' if drift.startswith('run') else 'agent_commands'
        if drift.endswith('terminal'):
            blocker.execute('UPDATE ' + table + " SET status='partial'")
        else:
            blocker.execute('UPDATE ' + table + " SET owner_epoch='changed-during-wait'")
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(case.ledger.complete, case.claim, case.digest)
            try:
                assert waiting.wait(3), 'complete never reached the contested transaction'
                assert not future.done(), 'writer did not wait for the held SQLite lock'
            finally:
                blocker.commit()
            changed = case.rows()
            with pytest.raises(CommandConflict):
                future.result(timeout=5)
    assert case.rows() == changed
    assert case.agent.executions == 0


def test_sealed_receipt_cannot_regress_to_claimed_after_verification(make_case, monkeypatch):
    case = make_case()
    verify = commands._verified_result
    changed = []
    def regress(*args, **kwargs):
        result = verify(*args, **kwargs)
        case.change('agent_commands', status='claimed', result_hash=None)
        changed.append(case.rows())
        return result
    monkeypatch.setattr(commands, '_verified_result', regress)
    emitted = []
    with pytest.raises(CommandConflict):
        case.post(on_delta=emitted.append)
    assert case.rows() == changed[0]
    assert not emitted and case.agent.executions == 0


def test_ignored_legacy_completion_write_is_not_success(make_case):
    case = make_case(claimed=True)
    with sqlite3.connect(case.store.path) as conn:
        conn.execute("CREATE TRIGGER ignore_completion BEFORE UPDATE ON agent_commands "
                     "BEGIN SELECT RAISE(IGNORE); END")
    before = case.rows()
    with pytest.raises(CommandConflict):
        case.ledger.complete(case.claim, case.digest)
    assert case.rows() == before
