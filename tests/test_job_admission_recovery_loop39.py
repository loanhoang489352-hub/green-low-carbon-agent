"""Synthetic admission receipts; no provider, user history or automatic replay."""
from pathlib import Path
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

import pytest

from server.chat_jobs import ChatJobStore
from server.errors import APIError


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    import socket
    def denied(*args, **kwargs): raise AssertionError('network denied')
    monkeypatch.setattr(socket, 'create_connection', denied)
    monkeypatch.setattr(socket, 'socket', denied)


@pytest.fixture
def receipts(tmp_path, monkeypatch):
    from agent.routing.demand import DialogueStateStore
    from server.job_receipts import JobReceiptStore
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    return JobReceiptStore(DialogueStateStore(tmp_path / 'synthetic-state.db'))


def row(receipts, job):
    with sqlite3.connect(receipts.store.path) as conn:
        conn.row_factory = sqlite3.Row
        return dict(conn.execute('SELECT * FROM agent_job_receipts WHERE job_id=?', (job,)).fetchone())


class Receipts:
    def __init__(self):
        self.calls = []
        self.fail_at = None

    def _call(self, phase, *args):
        self.calls.append((phase, *args))
        if phase == self.fail_at:
            raise APIError('DEPENDENCY_DOWN', 'synthetic-secret-not-public')

    def accept(self, user, job): self._call('accepted', user, job)
    def running(self, user, job): self._call('running', user, job)
    def finish(self, user, job, status): self._call('finished', user, job, status)
    def read(self, user, job): self._call('read', user, job); return None


def settled(store, user, job):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with store._lock:
            if store._jobs[job].completed_at is not None:
                return store.poll(user, job)
        time.sleep(.005)
    raise AssertionError('synthetic worker did not exit')


def test_receipt_is_saved_before_worker_execution():
    receipts = Receipts()
    store = ChatJobStore(receipt_store=receipts)
    try:
        def run(emit):
            assert [call[0] for call in receipts.calls] == ['accepted', 'running']
            return {'message': 'synthetic'}
        job = store.start('synthetic-a', run)
        assert settled(store, 'synthetic-a', job)['status'] == 'done'
        assert receipts.calls[-1] == ('finished', 'synthetic-a', job, 'done')
    finally:
        store.shutdown(wait=True)


def test_rejected_admission_never_submits_business():
    receipts = Receipts(); receipts.fail_at = 'accepted'
    store = ChatJobStore(receipt_store=receipts)
    try:
        with pytest.raises(APIError) as error:
            store.start('synthetic-a', lambda emit: pytest.fail('business executed'))
        assert error.value.code == 'DEPENDENCY_DOWN'
        assert not store._accounts and not store._jobs and not store._executor._threads
        assert 'synthetic-secret' not in str(error.value)
    finally:
        store.shutdown(wait=True)


@pytest.mark.parametrize('phase', ['running', 'finished'])
def test_failed_phase_cannot_publish_success_and_releases_capacity(phase):
    receipts = Receipts(); receipts.fail_at = phase
    store = ChatJobStore(max_running=1, receipt_store=receipts)
    business = []
    try:
        job = store.start('synthetic-a', lambda emit: business.append(1) or {'secret': 'late-result'})
        value = settled(store, 'synthetic-a', job)
        assert value['status'] == 'failed' and value['result'] is None
        assert value['error']['code'] == 'DEPENDENCY_DOWN'
        assert 'secret' not in json.dumps(value)
        assert business == ([] if phase == 'running' else [1])
        receipts.fail_at = None
        other = store.start('synthetic-a', lambda emit: {})
        assert settled(store, 'synthetic-a', other)['status'] == 'done'
    finally:
        store.shutdown(wait=True)


def test_submission_failure_archives_failed_admission(receipts, monkeypatch):
    store = ChatJobStore(receipt_store=receipts)
    def unavailable(fn): raise RuntimeError('private-submit-error')
    monkeypatch.setattr(store._executor, 'submit', unavailable)
    with pytest.raises(APIError) as error:
        store.start('synthetic-a', lambda emit: pytest.fail('executed'))
    assert error.value.code == 'DEPENDENCY_DOWN'
    assert not store._accounts and not store._jobs
    with sqlite3.connect(receipts.store.path) as conn:
        job, state = conn.execute('SELECT job_id,status FROM agent_job_receipts').fetchone()
    assert state == 'failed'
    assert store.poll('synthetic-a', job)['error']['code'] == 'JOB_FAILED'
    store.shutdown(wait=True)


def test_factory_is_lazy_and_factory_failures_are_redacted():
    calls = []
    def factory():
        calls.append(1)
        raise RuntimeError('private-factory-error')
    store = ChatJobStore(receipt_store=factory)
    assert calls == []
    with pytest.raises(APIError) as error:
        store.start('synthetic-a', lambda emit: pytest.fail('executed'))
    assert calls == [1] and error.value.code == 'DEPENDENCY_DOWN'
    assert 'private-factory' not in str(error.value)
    store.shutdown(wait=True)


def test_queued_receipt_and_cancellation_wait_for_real_worker_exit(receipts):
    store = ChatJobStore(max_running=1, max_queued=1, receipt_store=receipts)
    entered, release = threading.Event(), threading.Event()
    def block(emit):
        entered.set(); assert release.wait(5); return {'message': 'synthetic'}
    try:
        first = store.start('synthetic-a', block)
        assert entered.wait(2)
        second = store.start('synthetic-b', lambda emit: pytest.fail('cancelled queued business'))
        assert row(receipts, second)['status'] == 'accepted'
        assert row(receipts, second)['started_at'] is None
        assert store.poll('synthetic-b', second)['queued'] is True
        assert store.cancel('synthetic-b', second) is True
        with pytest.raises(APIError) as full:
            store.start('synthetic-c', block)
        assert full.value.code == 'RATE_LIMITED'
        assert row(receipts, second)['status'] == 'accepted'
        release.set()
        assert settled(store, 'synthetic-a', first)['status'] == 'done'
        assert settled(store, 'synthetic-b', second)['status'] == 'cancelled'
        assert row(receipts, second)['status'] == 'cancelled'
        assert row(receipts, second)['started_at'] is None
    finally:
        release.set(); store.shutdown(wait=True)


def test_terminal_transition_is_owned_and_cannot_be_overwritten(receipts):
    job = 'a' * 32
    receipts.accept('synthetic-a', job)
    for change in (lambda: receipts.running('synthetic-b', job),
                   lambda: receipts.finish('synthetic-b', job, 'done')):
        with pytest.raises(APIError): change()
    receipts.running('synthetic-a', job)
    receipts.finish('synthetic-a', job, 'done')
    frozen = row(receipts, job)
    for change in (lambda: receipts.accept('synthetic-a', job),
                   lambda: receipts.running('synthetic-a', job),
                   lambda: receipts.finish('synthetic-a', job, 'cancelled'),
                   lambda: receipts.finish('synthetic-a', job, 'invented')):
        with pytest.raises(APIError): change()
    assert row(receipts, job) == frozen


def test_other_owner_epoch_cannot_modify_receipt(receipts):
    from server.job_receipts import JobReceiptStore
    job = 'a' * 32
    receipts.accept('synthetic-a', job)
    other = JobReceiptStore(receipts.store, owner_epoch='legacy-no-proof')
    with pytest.raises(APIError): other.running('synthetic-a', job)
    with pytest.raises(APIError): other.finish('synthetic-a', job, 'failed')
    assert row(receipts, job)['status'] == 'accepted'


def test_read_does_not_create_missing_database_or_initialize_schema(receipts, monkeypatch):
    def denied(): pytest.fail('write path used by query')
    monkeypatch.setattr(receipts.store, '_connect', denied)
    assert receipts.read('synthetic-a', 'a' * 32) is None
    assert not receipts.store.path.exists()
    with sqlite3.connect(receipts.store.path) as conn: conn.execute('CREATE TABLE legacy(x)')
    assert receipts.read('synthetic-a', 'a' * 32) is None
    with sqlite3.connect(receipts.store.path) as conn:
        assert conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [('legacy',)]


@pytest.mark.parametrize('status', ['done', 'cancelled', 'failed'])
def test_terminal_fallback_never_claims_result_delivery(receipts, status, monkeypatch):
    job = 'a' * 32
    receipts.accept('synthetic-a', job); receipts.running('synthetic-a', job)
    receipts.finish('synthetic-a', job, status)
    before = row(receipts, job)
    def denied(): pytest.fail('query initialized write store')
    monkeypatch.setattr(receipts.store, '_connect', denied)
    value = receipts.read('synthetic-a', job)
    assert value['receipt'] == {'state': status, 'business_replayed': False}
    assert value['result'] is None and value['events'] == []
    assert value['status'] == ('cancelled' if status == 'cancelled' else 'failed')
    assert row(receipts, job) == before
    assert receipts.read('synthetic-b', job) is None
    assert receipts.read('synthetic-a', '../private') is None


def test_ram_result_expiry_keeps_admission_but_not_private_payload(receipts):
    store = ChatJobStore(max_completed=0, receipt_store=receipts)
    try:
        job = store.start('synthetic-a', lambda emit: {'message': 'private-answer-sentinel'})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with store._lock:
                if not store._accounts: break
            time.sleep(.005)
        value = store.poll('synthetic-a', job, after=7)
        assert value['cursor'] == 7 and value['error']['code'] == 'JOB_RESULT_UNAVAILABLE'
        assert value['result'] is None and job not in store._jobs
        assert row(receipts, job)['status'] == 'done'
        with sqlite3.connect(receipts.store.path) as conn:
            dump = '\n'.join(conn.iterdump())
        assert 'private-answer-sentinel' not in dump
        assert set(row(receipts, job)) == {'job_id','user_id','owner_epoch','status','created_at','started_at','completed_at'}
    finally:
        store.shutdown(wait=True)


def test_held_and_unknown_owners_are_not_called_interrupted(receipts):
    from server.job_receipts import JobReceiptStore
    for store, job in ((receipts, 'a' * 32),
                       (JobReceiptStore(receipts.store, owner_epoch='legacy-no-proof'), 'b' * 32)):
        store.accept('synthetic-a', job)
        value = store.read('synthetic-a', job)
        assert value['error']['code'] == 'JOB_STATE_UNAVAILABLE'
        assert value['receipt']['state'] == 'unavailable'
        assert 'resume_mode' not in value['receipt']


@pytest.mark.parametrize('phase', ['accepted', 'running', 'done'])
def test_real_owner_exit_survives_new_store_without_replay(tmp_path, monkeypatch, phase):
    from agent.routing.demand import DialogueStateStore
    from server.job_receipts import JobReceiptStore
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    path = tmp_path / 'child-state.db'; job = 'c' * 32
    code = '''import sys,socket
from agent.routing.demand import DialogueStateStore
from server.job_receipts import JobReceiptStore
def denied(*a,**k): raise AssertionError('network denied')
socket.socket=socket.create_connection=denied
s=JobReceiptStore(DialogueStateStore(sys.argv[1]));s.accept('synthetic-a','c'*32)
if sys.argv[2] in ('running','done'): s.running('synthetic-a','c'*32)
if sys.argv[2]=='done': s.finish('synthetic-a','c'*32,'done')
'''
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(root / 'src'), TMP=str(tmp_path), TEMP=str(tmp_path))
    result = subprocess.run([sys.executable, '-c', code, str(path), phase], env=env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    receipts = JobReceiptStore(DialogueStateStore(path))
    before = row(receipts, job)
    store = ChatJobStore(receipt_store=receipts)
    try:
        value = store.poll('synthetic-a', job, after=14)
        assert value['status'] == 'failed' and value['cursor'] == 14 and value['result'] is None
        expected = 'JOB_RESULT_UNAVAILABLE' if phase == 'done' else 'JOB_INTERRUPTED'
        assert value['error']['code'] == expected
        if phase != 'done':
            assert value['receipt'] == {'state':'interrupted','business_replayed':False,'resume_mode':'new_explicit_turn'}
        assert row(receipts, job) == before
        assert not store._executor._threads and not store._accounts
        with pytest.raises(APIError) as missing: store.poll('synthetic-b', job)
        assert missing.value.code == 'NOT_FOUND'
        with pytest.raises(APIError): store.cancel('synthetic-a', job)
    finally:
        store.shutdown(wait=True)


def test_poll_http_uses_canonical_owner_and_monotonic_cursor(receipts, monkeypatch):
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import server.chat_jobs as jobs
    job = 'a' * 32
    receipts.accept('synthetic-a', job); receipts.finish('synthetic-a', job, 'done')
    store = ChatJobStore(receipt_store=receipts)
    monkeypatch.setattr(jobs, 'get_chat_job_store', lambda: store)
    registry = RouterRegistry(); register_chat_routes(registry)
    outputs = []
    handler = SimpleNamespace(current_user={'user_id':'synthetic-a'}, path=f'/api/chat/jobs/{job}?after=12',
                              send_json=lambda value: outputs.append(value))
    registry.find('GET', handler.path.split('?')[0]).handler(handler)
    assert outputs[0]['cursor'] == 12 and outputs[0]['status'] == 'failed'
    assert outputs[0]['error']['code'] == 'JOB_RESULT_UNAVAILABLE'
    assert 'owner_epoch' not in json.dumps(outputs) and 'synthetic-a' not in json.dumps(outputs)
    handler.current_user = {'user_id':'synthetic-b'}
    with pytest.raises(APIError) as error: registry.find('GET', handler.path.split('?')[0]).handler(handler)
    assert error.value.code == 'NOT_FOUND'
    store.shutdown(wait=True)


def test_default_factory_is_durable_without_implicit_database_creation(tmp_path, monkeypatch):
    from agent.routing.demand import DialogueStateStore
    import agent.routing.demand as demand
    from server.chat_jobs import _durable_receipts
    path = tmp_path / 'isolated.db'
    monkeypatch.setattr(demand, 'DialogueStateStore', lambda: DialogueStateStore(path))
    receipts = _durable_receipts()
    assert receipts.store.path == path and not path.exists()
    assert receipts.read('synthetic-a', 'a' * 32) is None and not path.exists()


def test_real_queued_job_process_exit_leaves_both_admissions_queryable(tmp_path, monkeypatch):
    from agent.routing.demand import DialogueStateStore
    from server.job_receipts import JobReceiptStore
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path))
    path = tmp_path / 'real-queue.db'
    code = '''import json,socket,sys,threading
from agent.routing.demand import DialogueStateStore
from server.job_receipts import JobReceiptStore
from server.chat_jobs import ChatJobStore
import llm.client
def denied(*a,**k): raise AssertionError('network denied')
socket.socket=socket.create_connection=denied
entered=threading.Event();release=threading.Event()
def block(emit): entered.set();release.wait(30)
def forbidden(emit): raise AssertionError('queued business executed')
s=ChatJobStore(max_running=1,max_queued=1,receipt_store=JobReceiptStore(DialogueStateStore(sys.argv[1])))
a=s.start('synthetic-a',block)
assert entered.wait(5)
b=s.start('synthetic-b',forbidden)
print(json.dumps([a,b]),flush=True)
'''
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, PYTHONPATH=str(root / 'src'), TMP=str(tmp_path), TEMP=str(tmp_path))
    result = subprocess.run([sys.executable, '-c', code, str(path)], env=env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    first, second = json.loads(result.stdout)
    receipts = JobReceiptStore(DialogueStateStore(path))
    assert row(receipts, first)['status'] == 'running'
    assert row(receipts, second)['status'] == 'accepted'
    for user, job in (('synthetic-a', first), ('synthetic-b', second)):
        assert receipts.read(user, job)['error']['code'] == 'JOB_INTERRUPTED'


def test_business_dependency_error_is_not_misattributed_to_receipt_storage():
    store = ChatJobStore(receipt_store=Receipts())
    try:
        def business(emit): raise APIError('DEPENDENCY_DOWN', 'private-business-detail')
        job = store.start('synthetic-a', business)
        value = settled(store, 'synthetic-a', job)
        assert value['error']['code'] == 'INTERNAL'
        assert '接收回执' not in value['error']['message']
        assert 'private-business-detail' not in json.dumps(value)
    finally:
        store.shutdown(wait=True)
