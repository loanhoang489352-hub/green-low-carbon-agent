"""Persistent cancellation intent and cooperative commit fences on synthetic stores."""
from contextlib import closing
from pathlib import Path
import json
import socket
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from urllib.parse import urlsplit, unquote
from urllib.request import url2pathname

import pytest

from agent.routing.demand import DialogueStateStore
from agent.run_context import RunContext, activate_run, bind_run_journal
from agent.run_journal import RunJournal
from agent.trace import JobCancelled
from tests.test_agent_stage_tasks_loop11 import runtime

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    original = sqlite3.connect
    def connect(database, *args, **kwargs):
        value = str(database)
        if value.startswith('file:'): value = url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve().is_relative_to(tmp_path.resolve()), 'database escaped synthetic test'
        return original(database, *args, **kwargs)
    monkeypatch.setattr(sqlite3, 'connect', connect)
    def deny(*a, **k): pytest.fail('uncontrolled network')
    monkeypatch.setattr(socket, 'create_connection', deny)
    monkeypatch.setattr(socket.socket, 'connect', deny)
    # Cancellation tests do not exercise owner-exit lease proofs.
    from agent import run_ownership
    monkeypatch.setattr(run_ownership, 'register_owner', lambda *a: None)


def test_durable_request_is_seen_by_active_context_checkpoint(tmp_path):
    from agent.run_cancellation import request_run_cancel
    store = DialogueStateStore(tmp_path/'task.db')
    context = RunContext('synthetic-a', 'chat-a')
    with pytest.raises(JobCancelled):
        with activate_run(context):
            bind_run_journal(store)
            result = request_run_cancel(store.path, 'synthetic-a', 'chat-a', context.run_id)
            assert result['request_status'] == 'requested'
            assert result['run_status'] == 'running' and result['underlying_calls_stopped'] is None
            assert not context.cancel_event.is_set()
            context.checkpoint()
    assert context.status == 'cancelled' and context.cancel_event.is_set()
    assert context.journal.get('synthetic-a', 'chat-a', context.run_id)['status'] == 'cancelled'


def test_registered_exact_cancel_route_exists_without_agent(tmp_path, monkeypatch):
    from server.routers.chat import register_chat_routes
    from server import run_cancellation
    monkeypatch.setattr(run_cancellation, 'state_path', lambda: tmp_path/'task.db')
    registry = {}
    register_chat_routes(SimpleNamespace(add_route=lambda method, path, fn, **kw: registry.update({(method,path):(fn,kw)})))
    handler, options = registry['POST', '/api/agent/run/cancel']
    assert options['auth_required'] is True


def started(tmp_path, name='run-a'):
    store = DialogueStateStore(tmp_path/'task.db')
    journal = RunJournal(store, owner_epoch='loop34-synthetic-owner')
    journal.start(name, 'synthetic-a', 'chat-a')
    return store, journal


def intents(path):
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute('SELECT * FROM agent_run_cancellations').fetchall()


def test_request_is_idempotent_and_not_a_terminal_transition(tmp_path):
    from agent.run_cancellation import request_run_cancel
    store, journal = started(tmp_path)
    first = request_run_cancel(store.path, 'synthetic-a', 'chat-a', 'run-a')
    saved = intents(store.path)
    assert request_run_cancel(store.path, 'synthetic-a', 'chat-a', 'run-a') == first
    assert len(saved) == 1 and intents(store.path) == saved
    assert journal.get('synthetic-a', 'chat-a', 'run-a')['status'] == 'running'
    assert first['underlying_calls_stopped'] is None and not first['committed_artifacts_rolled_back']


@pytest.mark.parametrize('user,cid,rid',[('synthetic-b','chat-a','run-a'),('synthetic-a','chat-b','run-a'),('synthetic-a','chat-a','unknown')])
def test_unknown_and_foreign_runs_are_indistinguishable_and_do_not_write(tmp_path,user,cid,rid):
    from agent.run_cancellation import request_run_cancel
    store, journal = started(tmp_path)
    assert request_run_cancel(store.path,user,cid,rid) is None
    assert intents(store.path) == []
    assert journal.get('synthetic-a','chat-a','run-a')['status'] == 'running'


@pytest.mark.parametrize('status',['done','partial','failed','cancelled','conflicted','interrupted'])
def test_terminal_without_request_is_not_changed_or_given_fake_ack(tmp_path,status):
    from agent.run_cancellation import request_run_cancel
    store, journal = started(tmp_path)
    with closing(sqlite3.connect(store.path)) as conn:
        conn.execute('UPDATE agent_runs SET status=? WHERE run_id=?',(status,'run-a'));conn.commit()
    result=request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    assert result['run_status']==status and result['request_status']=='not_running'
    assert not result['cancellation_requested'] and intents(store.path)==[]


def test_cold_missing_database_and_old_schema_are_not_initialized(tmp_path):
    from agent.run_cancellation import request_run_cancel,RunCancellationUnavailable,cancellation_requested
    missing=tmp_path/'missing.db'
    with pytest.raises(RunCancellationUnavailable):request_run_cancel(missing,'synthetic-a','chat-a','run-a')
    assert not missing.exists()
    old=tmp_path/'legacy.db'
    with closing(sqlite3.connect(old)) as conn:
        conn.execute('CREATE TABLE agent_runs (run_id TEXT,user_id TEXT,conversation_id TEXT,status TEXT)')
        conn.execute("INSERT INTO agent_runs VALUES('run-a','synthetic-a','chat-a','running')");conn.commit()
    before=old.read_bytes()
    assert cancellation_requested(old,'synthetic-a','chat-a','run-a') is False
    with pytest.raises(RunCancellationUnavailable):request_run_cancel(old,'synthetic-a','chat-a','run-a')
    assert old.read_bytes()==before


def test_request_survives_an_independent_process_and_stops_next_boundary(tmp_path):
    store=DialogueStateStore(tmp_path/'task.db');context=RunContext('synthetic-a','chat-a')
    code="import sys,json;sys.path.insert(0,sys.argv[2]);from agent.run_cancellation import request_run_cancel;print(json.dumps(request_run_cancel(sys.argv[1],'synthetic-a','chat-a',sys.argv[3])))"
    with pytest.raises(JobCancelled):
        with activate_run(context):
            bind_run_journal(store)
            result=subprocess.run([sys.executable,'-c',code,str(store.path),str(ROOT/'src'),context.run_id],capture_output=True,text=True,encoding='utf-8',timeout=20)
            assert result.returncode==0,result.stderr
            assert json.loads(result.stdout)['request_status']=='requested'
            assert not context.cancel_event.is_set()
            context.checkpoint()
    assert context.status=='cancelled'


def test_prior_committed_state_is_kept_but_late_state_cannot_publish(tmp_path):
    from agent.run_cancellation import request_run_cancel
    store=DialogueStateStore(tmp_path/'task.db');context=RunContext('synthetic-a','chat-a')
    with pytest.raises(JobCancelled):
        with activate_run(context):
            bind_run_journal(store)
            state=store.load_for_update('synthetic-a','chat-a');state['goal']='original synthetic goal'
            store.save('synthetic-a','chat-a',state)
            late=store.load_for_update('synthetic-a','chat-a');late['goal']='late synthetic goal'
            request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
            store.save('synthetic-a','chat-a',late)
    assert store.load('synthetic-a','chat-a')['goal']=='original synthetic goal'
    record=context.journal.get('synthetic-a','chat-a',context.run_id)
    assert record['status']=='cancelled' and len(record['state_commits'])==1


def test_pending_intent_blocks_step_without_claiming_worker_acknowledged(tmp_path):
    from agent.run_cancellation import request_run_cancel
    store,journal=started(tmp_path)
    request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    with pytest.raises(JobCancelled):journal.step('run-a','synthetic-a','chat-a',{'id':0,'step':'done','status':'done'})
    record=journal.get('synthetic-a','chat-a','run-a')
    assert record['status']=='running' and record['steps']==[]


@pytest.mark.parametrize('status',['done','partial'])
def test_pending_request_fences_success_finish_then_original_cancel_acknowledges(tmp_path,status):
    from agent.run_cancellation import request_run_cancel
    store,journal=started(tmp_path)
    request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    with pytest.raises(JobCancelled):journal.finish('run-a','synthetic-a','chat-a',status=status,budget={})
    assert journal.get('synthetic-a','chat-a','run-a')['status']=='running'
    journal.finish('run-a','synthetic-a','chat-a',status='cancelled',budget={'stop_code':'CANCELLED'},error_code='CANCELLED')
    result=request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    assert result['request_status']=='acknowledged' and result['run_status']=='cancelled'
    assert result['underlying_calls_stopped'] is None


def test_failure_after_request_is_not_relabelled_as_stop_ack(tmp_path):
    from agent.run_cancellation import request_run_cancel
    store,journal=started(tmp_path)
    request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    journal.finish('run-a','synthetic-a','chat-a',status='failed',budget={},error_code='ERROR')
    result=request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    assert result['request_status']=='not_running' and result['run_status']=='failed'
    assert result['cancellation_requested'] is True


def test_finish_and_request_are_serialized_by_real_connections(tmp_path):
    from agent.run_cancellation import request_run_cancel
    store,journal=started(tmp_path)
    for index in range(5):
        rid='race-'+str(index);journal.start(rid,'synthetic-a','chat-a');barrier=Barrier(2)
        def finish():
            barrier.wait()
            try:journal.finish(rid,'synthetic-a','chat-a',status='done',budget={});return 'done'
            except JobCancelled:return 'cancel_seen'
        def cancel():
            barrier.wait();return request_run_cancel(store.path,'synthetic-a','chat-a',rid)
        with ThreadPoolExecutor(max_workers=2) as executor:
            a=executor.submit(finish);b=executor.submit(cancel);finished=a.result();request=b.result()
        record=journal.get('synthetic-a','chat-a',rid)
        assert (finished,request['request_status'],record['status']) in [('done','not_running','done'),('cancel_seen','requested','running')]


def test_cancel_insert_failure_rolls_back_and_error_does_not_echo_storage(tmp_path):
    from agent.run_cancellation import request_run_cancel,RunCancellationUnavailable
    store,journal=started(tmp_path)
    with closing(sqlite3.connect(store.path)) as conn:
        conn.execute("CREATE TRIGGER reject_cancel BEFORE INSERT ON agent_run_cancellations BEGIN SELECT RAISE(ABORT,'synthetic-private-db-detail'); END");conn.commit()
    with pytest.raises(RunCancellationUnavailable) as caught:request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    assert 'synthetic-private' not in str(caught.value) and intents(store.path)==[]
    assert journal.get('synthetic-a','chat-a','run-a')['status']=='running'


def test_corrupt_intent_cannot_cancel_another_scope_or_be_rewritten(tmp_path):
    from agent.run_cancellation import request_run_cancel,RunCancellationUnavailable
    from agent.run_journal import RunJournalUnavailable
    store,journal=started(tmp_path)
    with closing(sqlite3.connect(store.path)) as conn:
        conn.execute("INSERT INTO agent_run_cancellations(run_id,user_id,conversation_id) VALUES('run-a','synthetic-b','chat-a')");conn.commit()
    before=intents(store.path)
    with pytest.raises(RunCancellationUnavailable):request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    with pytest.raises(RunJournalUnavailable):journal.check_cancellation('run-a','synthetic-a','chat-a')
    assert intents(store.path)==before


@pytest.mark.parametrize('body',[None,[],{}, {'conversation_id':'chat-a'}, {'conversation_id':'chat-a','run_id':True},
    {'conversation_id':1,'run_id':'run-a'}, {'conversation_id':'chat-a','run_id':'run-a','user_id':'synthetic-b'},
    {'conversation_id':'chat-a','run_id':'run-a','path':'synthetic-private'}])
def test_http_body_is_strict_and_authentication_precedes_storage(tmp_path,monkeypatch,body):
    from server import run_cancellation as api
    from server.errors import APIError
    def deny_path():pytest.fail('invalid request touched storage')
    monkeypatch.setattr(api,'state_path',deny_path)
    with pytest.raises(APIError) as caught:api.cancel_run(None,body)
    assert caught.value.code=='UNAUTHORIZED'
    with pytest.raises(APIError) as caught:api.cancel_run('synthetic-a',body)
    assert caught.value.code=='BAD_REQUEST'


def test_registered_route_uses_auth_owner_and_cold_fixed_database(tmp_path,monkeypatch):
    from server.routers.chat import register_chat_routes
    from server import run_cancellation as api
    from server.errors import APIError
    store,journal=started(tmp_path);monkeypatch.setattr(api,'state_path',lambda:store.path)
    registry={};register_chat_routes(SimpleNamespace(add_route=lambda method,path,fn,**kw:registry.update({(method,path):(fn,kw)})))
    fn,options=registry['POST','/api/agent/run/cancel'];assert options['auth_required'] is True
    class Handler:
        current_user={'user_id':'synthetic-b'}
        @property
        def agent(self):raise AssertionError('cold cancellation loaded agent')
        def send_json(self,result):self.result=json.loads(json.dumps(result))
    handler=Handler();body={'conversation_id':'chat-a','run_id':'run-a'}
    with pytest.raises(APIError) as caught:fn(handler,body)
    assert caught.value.code=='NOT_FOUND' and intents(store.path)==[]
    handler.current_user={'user_id':'synthetic-a'};fn(handler,body)
    assert handler.result['request_status']=='requested'
    assert not any(word in json.dumps(handler.result) for word in ('owner_epoch','claim_token','task.db'))


def test_controlled_model_late_return_is_cancelled_without_final_or_command_success(runtime):
    from agent.run_context import current_run
    from agent.run_cancellation import request_run_cancel
    original=runtime.model.chat;seen=[]
    def cancel_then_return(*args,**kwargs):
        context=current_run();seen.append((context.run_id,context.conversation_id))
        result=request_run_cancel(runtime.agent._dialogue_store.path,'synthetic-a',context.conversation_id,context.run_id)
        assert result['request_status']=='requested' and not context.cancel_event.is_set()
        return original(*args,**kwargs)
    runtime.model.chat=cancel_then_return
    with pytest.raises(JobCancelled):runtime.agent.chat_enhanced('synthetic-a','明天从杭州东站出发去杭州旅游1天，当天往返',command_id='a'*32)
    rid,cid=seen[0];journal=RunJournal(runtime.agent._dialogue_store)
    assert journal.get('synthetic-a',cid,rid)['status']=='cancelled'
    assert journal.public_plan('synthetic-a',cid,rid) is None
    with closing(sqlite3.connect(runtime.agent._dialogue_store.path)) as conn:
        assert conn.execute('SELECT status FROM agent_commands WHERE command_id=?',('a'*32,)).fetchone()[0]=='cancelled'


def test_cancel_between_final_checkpoint_and_success_finish_cannot_return_done(tmp_path,monkeypatch):
    from agent.run_cancellation import request_run_cancel
    store=DialogueStateStore(tmp_path/'task.db');context=RunContext('synthetic-a','chat-a')
    with pytest.raises(JobCancelled):
        with activate_run(context):
            bind_run_journal(store);original=context.journal.finish
            def finish(*args,**kwargs):
                if kwargs['status']=='done':request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
                return original(*args,**kwargs)
            monkeypatch.setattr(context.journal,'finish',finish)
    assert context.status=='cancelled'
    assert context.journal.get('synthetic-a','chat-a',context.run_id)['status']=='cancelled'


def test_request_after_precheckpoint_rolls_back_state_write_in_same_transaction(tmp_path,monkeypatch):
    from agent.run_cancellation import request_run_cancel
    store=DialogueStateStore(tmp_path/'task.db');context=RunContext('synthetic-a','chat-a')
    with pytest.raises(JobCancelled):
        with activate_run(context):
            bind_run_journal(store);state=store.load_for_update('synthetic-a','chat-a');state['goal']='must rollback'
            original=store._connect;fired=[]
            def connect():
                conn=original()
                if not fired:
                    fired.append(True);request_run_cancel(store.path,'synthetic-a','chat-a',context.run_id)
                return conn
            monkeypatch.setattr(store,'_connect',connect)
            store.save('synthetic-a','chat-a',state)
    assert store.load('synthetic-a','chat-a')=={}
    assert context.journal.get('synthetic-a','chat-a',context.run_id)['state_commits']==[]


def test_foreign_finish_is_rejected_before_reading_an_owned_cancel_intent(tmp_path):
    from agent.run_cancellation import request_run_cancel
    from agent.routing.state_version import StateConflict
    store,journal=started(tmp_path)
    request_run_cancel(store.path,'synthetic-a','chat-a','run-a')
    with pytest.raises(StateConflict):journal.finish('run-a','synthetic-b','chat-a',status='done',budget={})
    assert journal.get('synthetic-a','chat-a','run-a')['status']=='running'


def test_controlled_public_lookup_return_cannot_append_observation_after_request(runtime):
    from agent.run_context import current_run
    from agent.run_cancellation import request_run_cancel
    from agent.travel import journey
    original=journey.urlopen;seen=[]
    def cancel_on_result(*args,**kwargs):
        response=original(*args,**kwargs);context=current_run();seen.append((context.run_id,context.conversation_id))
        request_run_cancel(runtime.agent._dialogue_store.path,'synthetic-a',context.conversation_id,context.run_id)
        return response
    journey.urlopen=cancel_on_result
    try:
        with pytest.raises(JobCancelled):runtime.agent.chat_enhanced('synthetic-a','明天从杭州东站出发去杭州旅游1天，当天往返',command_id='b'*32)
    finally:journey.urlopen=original
    rid,cid=seen[0];journal=RunJournal(runtime.agent._dialogue_store)
    assert journal.get('synthetic-a',cid,rid)['status']=='cancelled'
    assert journal.observations('synthetic-a',cid,rid)==[]
    assert journal.public_plan('synthetic-a',cid,rid) is None
