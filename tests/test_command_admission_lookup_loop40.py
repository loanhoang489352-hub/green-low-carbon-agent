"""Command recovery before Run creation; isolated metadata, no business replay."""
import sqlite3
import tempfile
from pathlib import Path
import json
import os
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

import agent.commands as commands
from agent.commands import read_command_status
from agent.routing.demand import DialogueStateStore
from server.job_receipts import JobReceiptStore
from server.chat_jobs import ChatJobStore
from server.errors import APIError
from tests.test_chat_polling import routes, Handler, call


KEY = 'a' * 32
JOB = 'b' * 32
DIGEST = 'c' * 64
LINK_SCHEMA = '''CREATE TABLE IF NOT EXISTS agent_job_commands (
 job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, command_id TEXT NOT NULL,
 request_hash TEXT NOT NULL
);'''


@pytest.fixture(scope='module')
def lease_dir(tmp_path_factory):
    return tmp_path_factory.mktemp('loop40-owner')


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import llm.client
    import socket
    def denied(*args, **kwargs): raise AssertionError('external socket denied')
    monkeypatch.setattr(socket, 'socket', denied)
    monkeypatch.setattr(socket, 'create_connection', denied)


@pytest.fixture
def state(tmp_path, monkeypatch, lease_dir):
    monkeypatch.setattr(tempfile, 'tempdir', str(lease_dir))
    store = DialogueStateStore(tmp_path / 'synthetic-state.db')
    monkeypatch.setattr(commands, 'command_read_paths', lambda: (store.path, tmp_path / 'absent-stm.db'))
    return store


def legacy_link(store, *, status=None):
    receipts = JobReceiptStore(store)
    receipts.accept('synthetic-a', JOB)
    if status: receipts.finish('synthetic-a', JOB, status)
    with sqlite3.connect(store.path) as conn:
        conn.executescript(LINK_SCHEMA)
        conn.execute('INSERT INTO agent_job_commands VALUES(?,?,?,?)', (JOB, 'synthetic-a', KEY, DIGEST))


def test_accepted_command_is_queryable_before_agent_claim(state):
    legacy_link(state)
    value = read_command_status('synthetic-a', KEY)
    assert value is not None and value['status'] == 'pending'
    assert value['conversation_id'] is None and 'result' not in value


def test_queued_cancelled_command_does_not_become_missing(state):
    legacy_link(state, status='cancelled')
    value = read_command_status('synthetic-a', KEY)
    assert value is not None and value['status'] == 'cancelled'
    assert value['conversation_id'] is None and 'result' not in value


def associated(store, job=JOB, command=KEY, owner='synthetic-a'):
    receipts = JobReceiptStore(store)
    receipts.accept(owner, job, {'command_id': command, 'command_fingerprint': DIGEST})
    return receipts


def dump(store):
    with sqlite3.connect(store.path) as conn: return '\n'.join(conn.iterdump())


def settled(store, owner, job):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with store._lock:
            if store._jobs[job].completed_at is not None: return store.poll(owner, job)
        time.sleep(.005)
    raise AssertionError('worker did not exit')


def test_real_acceptance_writes_only_identity_binding_metadata(state):
    associated(state)
    with sqlite3.connect(state.path) as conn:
        assert conn.execute('SELECT * FROM agent_job_commands').fetchall() == [(JOB, 'synthetic-a', KEY, DIGEST)]
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='agent_commands'").fetchone() is None
    value = read_command_status('synthetic-a', KEY)
    assert value['admission'] == {'phase':'accepted','scope':'transport_admission_only','business_replayed':False,'owner_state':'held'}
    assert value['admission_cancel_ref'] == {'schema_version':1,'command_id':KEY,'job_id':JOB}
    encoded = json.dumps({key: item for key, item in value.items() if key != 'admission_cancel_ref'})
    assert JOB not in encoded and DIGEST not in encoded and 'synthetic-a' not in encoded and 'owner_epoch' not in encoded
    assert read_command_status('synthetic-b', KEY) is None


@pytest.mark.parametrize('phase,expected', [('running','pending'),('failed','failed'),('cancelled','cancelled'),('done','unavailable')])
def test_transport_phase_does_not_forge_canonical_result(state, phase, expected):
    receipts = associated(state)
    if phase == 'running': receipts.running('synthetic-a', JOB)
    else: receipts.finish('synthetic-a', JOB, phase)
    value = read_command_status('synthetic-a', KEY)
    assert value['status'] == expected and value['conversation_id'] is None and 'result' not in value
    assert value['admission']['phase'] == phase
    assert 'cancel_ref' not in value


def test_fallback_when_another_account_has_canonical_command(state):
    ledger = commands.CommandLedger(state)
    ledger.claim('synthetic-b', KEY, DIGEST)
    associated(state)
    assert read_command_status('synthetic-a', KEY)['admission']['phase'] == 'accepted'
    other = read_command_status('synthetic-b', KEY)
    assert other == {'schema_version':1,'status':'pending','conversation_id':None}


def test_canonical_command_is_authoritative_even_if_admission_disagrees(state):
    ledger = commands.CommandLedger(state)
    ledger.claim('synthetic-a', KEY, DIGEST)
    with sqlite3.connect(state.path) as conn:
        conn.execute("UPDATE agent_commands SET status='failed' WHERE user_id='synthetic-a'")
    associated(state).finish('synthetic-a', JOB, 'cancelled')
    assert read_command_status('synthetic-a', KEY) == {'schema_version':1,'status':'failed','conversation_id':None}


@pytest.mark.parametrize('damage', ['dangling','cross_owner','bad_digest','multiple','bad_phase'])
def test_inconsistent_or_ambiguous_binding_fails_closed(state, damage):
    associated(state)
    with sqlite3.connect(state.path) as conn:
        if damage == 'dangling': conn.execute('DELETE FROM agent_job_receipts WHERE job_id=?', (JOB,))
        if damage == 'cross_owner': conn.execute("UPDATE agent_job_receipts SET user_id='synthetic-b' WHERE job_id=?", (JOB,))
        if damage == 'bad_digest': conn.execute("UPDATE agent_job_commands SET request_hash='private-sentinel'")
        if damage == 'bad_phase':
            conn.execute('PRAGMA ignore_check_constraints=ON')
            conn.execute("UPDATE agent_job_receipts SET status='invented'")
    if damage == 'multiple': associated(state, job='d' * 32)
    value = read_command_status('synthetic-a', KEY)
    assert value == {'schema_version':1,'status':'unavailable','conversation_id':None}
    assert 'private-sentinel' not in json.dumps(value)


def test_missing_database_old_receipt_and_absent_link_keep_not_found(state):
    assert read_command_status('synthetic-a', KEY) is None and not state.path.exists()
    JobReceiptStore(state).accept('synthetic-a', JOB)
    assert read_command_status('synthetic-a', KEY) is None
    with sqlite3.connect(state.path) as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='agent_job_commands'").fetchone() is None


def test_link_insert_failure_rolls_back_admission_before_queue(state):
    from agent.job_admissions import LINK_SCHEMA as schema
    receipts = JobReceiptStore(state)
    receipts.accept('synthetic-a', JOB)
    with sqlite3.connect(state.path) as conn:
        conn.executescript(schema)
        conn.execute("CREATE TRIGGER reject_link BEFORE INSERT ON agent_job_commands BEGIN SELECT RAISE(ABORT,'private-trigger-sentinel'); END")
    store = ChatJobStore(receipt_store=receipts)
    try:
        with pytest.raises(APIError) as error:
            store.start('synthetic-b', lambda emit: pytest.fail('executed'), command={'command_id':KEY,'command_fingerprint':DIGEST})
        assert error.value.code == 'DEPENDENCY_DOWN' and 'private-trigger' not in str(error.value)
        assert not store._jobs and not store._accounts and not store._executor._threads
        with sqlite3.connect(state.path) as conn:
            assert conn.execute('SELECT job_id FROM agent_job_receipts').fetchall() == [(JOB,)]
            assert conn.execute('SELECT * FROM agent_job_commands').fetchall() == []
    finally: store.shutdown(wait=True)


def test_queued_then_running_then_cancelled_without_agent_claim(state):
    store = ChatJobStore(max_running=1, max_queued=1, receipt_store=JobReceiptStore(state))
    first_entered, first_release, second_entered, second_release = (threading.Event() for _ in range(4))
    def first(emit): first_entered.set(); assert first_release.wait(5); return {}
    def second(emit, delta, cancel):
        from agent.trace import JobCancelled
        second_entered.set(); assert second_release.wait(5)
        assert cancel.is_set(); raise JobCancelled()
    try:
        a = store.start('synthetic-b', first); assert first_entered.wait(2)
        b = store.start('synthetic-a', second, command={'command_id':KEY,'command_fingerprint':DIGEST})
        assert read_command_status('synthetic-a', KEY)['admission']['phase'] == 'accepted'
        first_release.set(); assert second_entered.wait(2)
        assert read_command_status('synthetic-a', KEY)['admission']['phase'] == 'running'
        store.cancel('synthetic-a', b)
        assert read_command_status('synthetic-a', KEY)['status'] == 'pending'
        second_release.set()
        assert settled(store, 'synthetic-a', b)['status'] == 'cancelled'
        assert read_command_status('synthetic-a', KEY)['status'] == 'cancelled'
        assert settled(store, 'synthetic-b', a)['status'] == 'done'
    finally:
        first_release.set(); second_release.set(); store.shutdown(wait=True)


def test_http202_binds_canonical_owner_and_original_request_hash(state, routes, monkeypatch):
    import server.chat_jobs as jobs
    registry, _, _ = routes
    store = ChatJobStore(receipt_store=JobReceiptStore(state))
    entered, release = threading.Event(), threading.Event()
    seen = []
    def execute(user, message, conversation, **kwargs):
        seen.append((user, kwargs)); entered.set(); assert release.wait(5)
        return SimpleNamespace(message='synthetic')
    handler = Handler(user='synthetic-a', agent=SimpleNamespace(chat_enhanced=execute))
    monkeypatch.setattr(jobs, 'get_chat_job_store', lambda: store)
    data = {'message':'synthetic-request','command_id':KEY,'start_new':True,'user_id':'synthetic-spoof',
            'command_fingerprint':'untrusted-client-digest'}
    try:
        status, payload = call(registry, handler, 'POST', '/api/chat/jobs', data)
        assert status == 202 and entered.wait(2)
        with sqlite3.connect(state.path) as conn:
            binding = conn.execute('SELECT user_id,command_id,request_hash FROM agent_job_commands').fetchone()
        expected = commands.fingerprint({'message':'synthetic-request','conversation_id':None,'plan_action':None,'location':None,'start_new':True})
        assert binding == ('synthetic-a', KEY, expected)
        assert seen[0][0] == 'synthetic-a' and seen[0][1]['command_fingerprint'] == expected
        response = call(registry, Handler(user='synthetic-a'), 'GET', '/api/chat/commands/' + KEY)
        assert response[0] == 200 and response[1]['status'] == 'pending'
        with pytest.raises(APIError) as error:
            call(registry, Handler(user='synthetic-spoof'), 'GET', '/api/chat/commands/' + KEY)
        assert error.value.code == 'NOT_FOUND'
        release.set(); settled(store, 'synthetic-a', payload['job_id'])
    finally: release.set(); store.shutdown(wait=True)


@pytest.mark.parametrize('phase', ['accepted','running'])
def test_process_exit_recovery_needs_only_stored_command_id(state, lease_dir, phase):
    root = Path(__file__).resolve().parents[1]
    code = '''import socket,sys,threading
from agent.routing.demand import DialogueStateStore
from server.chat_jobs import ChatJobStore
from server.job_receipts import JobReceiptStore
import llm.client
def denied(*a,**k): raise AssertionError('external socket denied')
socket.socket=socket.create_connection=denied
entered=threading.Event();release=threading.Event()
def block(emit): entered.set();release.wait(30)
store=ChatJobStore(max_running=1,max_queued=1,receipt_store=JobReceiptStore(DialogueStateStore(sys.argv[1])))
command={'command_id':'a'*32,'command_fingerprint':'c'*64}
if sys.argv[2]=='accepted':
 store.start('synthetic-b',block);assert entered.wait(5)
 store.start('synthetic-a',lambda emit: (_ for _ in ()).throw(AssertionError('queued executed')),command=command)
else:
 store.start('synthetic-a',block,command=command);assert entered.wait(5)
print('ready',flush=True)
'''
    result = subprocess.run([sys.executable,'-c',code,str(state.path),phase],
                            env=dict(os.environ,PYTHONPATH=str(root/'src'),TMP=str(lease_dir),TEMP=str(lease_dir)),
                            capture_output=True,text=True,timeout=15)
    assert result.returncode == 0 and result.stdout.strip() == 'ready', result.stderr
    before = dump(state)
    value = read_command_status('synthetic-a', KEY)
    assert value['status'] == 'interrupted' and value['archived'] is False
    assert value['admission']['phase'] == phase and value['interruption']['saved_steps'] == 0
    assert value['interruption']['business_replayed'] is False and value['interruption']['resume_mode'] == 'new_explicit_turn'
    assert dump(state) == before and not (state.path.parent/'absent-stm.db').exists()


def test_unknown_owner_keeps_pending_without_inventing_exit(state):
    associated(state)
    with sqlite3.connect(state.path) as conn: conn.execute("UPDATE agent_job_receipts SET owner_epoch='legacy-unproven'")
    value = read_command_status('synthetic-a', KEY)
    assert value['status'] == 'pending' and value['admission']['owner_state'] == 'unknown'
    assert 'interruption' not in value


def test_lookup_is_readonly_and_does_not_import_agent_startup(state, monkeypatch):
    associated(state); before = dump(state)
    original = sqlite3.connect; statements = []
    deny = {sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_ALTER_TABLE}
    def connect(*args, **kwargs):
        conn = original(*args, **kwargs)
        conn.set_authorizer(lambda action,*rest: sqlite3.SQLITE_DENY if action in deny else sqlite3.SQLITE_OK)
        conn.set_trace_callback(statements.append)
        return conn
    with monkeypatch.context() as patch:
        patch.setattr(commands.sqlite3, 'connect', connect)
        patch.setitem(sys.modules, 'agent.core', SimpleNamespace())
        assert read_command_status('synthetic-a', KEY)['status'] == 'pending'
    assert dump(state) == before
    assert any('LIMIT 2' in statement for statement in statements)
    assert not any(statement.lstrip().split()[0].upper() in ('INSERT','UPDATE','DELETE','CREATE','ALTER') for statement in statements)


@pytest.mark.parametrize('invalid', [None, {'command_id':KEY}, {'command_id':KEY,'command_fingerprint':'secret'},
                                     {'command_id':KEY,'command_fingerprint':DIGEST,'user_id':'spoof'}])
def test_invalid_binding_is_not_accepted_or_persisted(state, invalid):
    if invalid is None: invalid = []
    with pytest.raises(APIError): JobReceiptStore(state).accept('synthetic-a', JOB, invalid)
    assert not state.path.exists()


def test_submit_failure_remains_queryable_by_command(state, monkeypatch):
    store = ChatJobStore(receipt_store=JobReceiptStore(state))
    def denied(fn): raise RuntimeError('synthetic-submit-failure')
    monkeypatch.setattr(store._executor, 'submit', denied)
    try:
        with pytest.raises(APIError):
            store.start('synthetic-a', lambda emit: pytest.fail('executed'), command={'command_id':KEY,'command_fingerprint':DIGEST})
        assert read_command_status('synthetic-a', KEY)['status'] == 'failed'
        assert not store._jobs and not store._accounts
    finally: store.shutdown(wait=True)
