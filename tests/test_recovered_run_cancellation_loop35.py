"""Explicit disconnected cancellation over owned GET, real HTTP and native DOM contracts."""
from contextlib import closing
from copy import deepcopy
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from threading import Event, Thread
from types import SimpleNamespace
from urllib.parse import urlsplit, unquote
from urllib.request import url2pathname

import pytest

from agent.commands import CommandLedger, Claim, fingerprint, read_command_status
from agent.run_journal import RunJournal
from agent.routing.demand import DialogueStateStore
from tests.test_agent_stage_tasks_loop11 import runtime

ROOT=Path(__file__).resolve().parents[1]
KEY='a'*32
RID='b'*32
_SOCKET_CONNECT=socket.socket.connect
_CREATE_CONNECTION=socket.create_connection


@pytest.fixture(scope='module')
def lease_directory(tmp_path_factory):
    return tmp_path_factory.mktemp('loop35-owner-leases')


@pytest.fixture(autouse=True)
def isolation(tmp_path,monkeypatch,lease_directory):
    original=sqlite3.connect
    def connect(database,*args,**kwargs):
        value=str(database)
        if value.startswith('file:'):value=url2pathname(unquote(urlsplit(value).path))
        assert Path(value).resolve().is_relative_to(tmp_path.resolve()),'database escaped synthetic directory'
        return original(database,*args,**kwargs)
    monkeypatch.setattr(sqlite3,'connect',connect)
    def deny(*a,**kw):pytest.fail('uncontrolled network')
    monkeypatch.setattr(socket,'create_connection',deny)
    monkeypatch.setattr(socket.socket,'connect',deny)
    from agent import run_ownership
    monkeypatch.setattr(run_ownership,'_directory',lambda:lease_directory)
    from agent.cache import query_cache
    monkeypatch.setattr(query_cache,'_cache_instance',None)
    monkeypatch.setattr(query_cache,'DATA_DIR',tmp_path)


@pytest.fixture
def pending(tmp_path,monkeypatch):
    import agent.commands as commands
    store=DialogueStateStore(tmp_path/'task.db');ledger=CommandLedger(store)
    row,won=ledger.claim('synthetic-a',KEY,fingerprint({'synthetic':True}));assert won
    journal=RunJournal(store);journal.start(RID,'synthetic-a','chat-a')
    ledger.bind(Claim(ledger,'synthetic-a',KEY,row['claim_token']),RID,'chat-a')
    monkeypatch.setattr(commands,'command_read_paths',lambda:(store.path,tmp_path/'absent-stm.db'))
    return SimpleNamespace(store=store,ledger=ledger,journal=journal)


def test_owned_pending_get_offers_frozen_cancel_reference_without_claiming_worker_alive(pending):
    value=read_command_status('synthetic-a',KEY)
    assert value['status']=='pending' and 'result' not in value
    assert value['cancel_ref']=={'schema_version':1,'run_id':RID,'conversation_id':'chat-a'}
    assert value['cancellation_requested'] is False
    assert not any(key in value for key in ('worker_alive','owner_epoch','claim_token'))


def node(code,value=None):
    result=subprocess.run(['node','-e',code,json.dumps(value,ensure_ascii=False)],capture_output=True,text=True,encoding='utf-8',timeout=15)
    assert result.returncode==0,result.stderr


def test_client_has_strict_reference_codec_and_preserves_nonce_only_storage():
    module=json.dumps(str(ROOT/'web/chat-commands.js'))
    node('const assert=require("assert/strict"),api=require('+module+');'+'''
    const ref={schema_version:1,run_id:'b'.repeat(32),conversation_id:'chat-a'};
    assert.deepEqual(api.cancelReference(ref),ref);
    assert.equal(api.cancelReference({...ref,schema_version:true}),null);
    assert.equal(api.cancelReference({...ref,private:'never echo'}),null);
    const storage={value:null,setItem(k,v){this.value=v;},getItem(){return this.value;},removeItem(){this.value=null;}};
    const client=api.create({storage,crypto:{getRandomValues(v){v.fill(2);return v;}}});
    const handle=client.begin('account/synthetic-a',{message:'synthetic-private-message'});client.markSubmitted(handle,'account/synthetic-a');
    assert.deepEqual(Object.keys(JSON.parse(storage.value)).sort(),['command_id','owner_id','schema_version']);
    assert.ok(!storage.value.includes('chat-a')&&!storage.value.includes('run_id')&&!storage.value.includes('synthetic-private-message'));
    ''')


def test_pending_reference_read_is_ro_and_requested_is_not_ack(pending,monkeypatch):
    from agent.run_cancellation import request_run_cancel
    request_run_cancel(pending.store.path,'synthetic-a','chat-a',RID)
    original=sqlite3.connect;writes=[]
    def connect(database,*args,**kwargs):
        assert kwargs.get('uri') and 'mode=ro' in str(database)
        conn=original(database,*args,**kwargs)
        def authorize(action,*args):
            if action in {sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,
                          sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_CREATE_INDEX,sqlite3.SQLITE_ALTER_TABLE}:
                writes.append(action);return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        conn.set_authorizer(authorize);return conn
    monkeypatch.setattr(sqlite3,'connect',connect)
    value=read_command_status('synthetic-a',KEY)
    assert value['status']=='pending' and value['cancellation_requested'] is True
    assert value['cancel_ref']['run_id']==RID and not writes
    assert read_command_status('synthetic-b',KEY) is None


@pytest.mark.parametrize('change', ['legacy','unbound','terminal','wrong_epoch','exited'])
def test_no_cancel_locator_when_control_target_cannot_be_proven(pending,change):
    with closing(sqlite3.connect(pending.store.path)) as conn:
        if change=='legacy':conn.execute('DROP TABLE agent_run_cancellations')
        elif change=='unbound':conn.execute('UPDATE agent_commands SET run_id=NULL,conversation_id=NULL')
        elif change=='terminal':conn.execute("UPDATE agent_runs SET status='cancelled'")
        elif change=='wrong_epoch':conn.execute("UPDATE agent_runs SET owner_epoch='synthetic-other-epoch'")
        else:
            conn.execute("UPDATE agent_runs SET owner_epoch='synthetic-exited'")
            conn.execute("UPDATE agent_commands SET owner_epoch='synthetic-exited'")
        conn.commit()
    # An absent owner record is unknown, never proof of process exit.
    if change=='exited':
        from agent import run_ownership
        from contextlib import contextmanager
        @contextmanager
        def exited(*args):yield 'exited'
        # Only this branch's deterministic proof is controlled; other tests use real leases.
        with pytest.MonkeyPatch.context() as m:
            m.setattr(run_ownership,'owner_state',exited)
            value=read_command_status('synthetic-a',KEY)
        assert value['status']=='interrupted'
    else:value=read_command_status('synthetic-a',KEY)
    assert 'cancel_ref' not in value and 'cancellation_requested' not in value


def test_corrupt_intent_is_fixed_unavailable_not_echoed_or_repaired(pending):
    from agent.commands import CommandUnavailable
    with closing(sqlite3.connect(pending.store.path)) as conn:
        conn.execute('INSERT INTO agent_run_cancellations(run_id,user_id,conversation_id) VALUES(?,?,?)',
                     (RID,'private-synthetic-other-owner','chat-a'));conn.commit()
    with pytest.raises(CommandUnavailable) as error:read_command_status('synthetic-a',KEY)
    assert 'private-synthetic' not in str(error.value)
    with closing(sqlite3.connect(pending.store.path)) as conn:
        assert conn.execute('SELECT user_id FROM agent_run_cancellations').fetchone()[0]=='private-synthetic-other-owner'


@pytest.mark.parametrize('case', ['requested','acknowledged','not_running','terminal','already_requested',
    'missing','changed','malformed_ref','legacy','double_click','lost_post','bad_receipt',
    'late_get_identity','late_post_identity','new_nonce','old_helper','token_during_json'])
def test_native_recovery_ui_contract(case):
    result=subprocess.run(['node',str(ROOT/'tests/recovered_run_cancellation_loop35.cjs'),case,str(ROOT)],
                          capture_output=True,text=True,encoding='utf-8',timeout=20)
    assert result.returncode==0,result.stderr


@pytest.mark.parametrize('patch', [{'run_id':'foreign'}, {'conversation_id':'other'}, {'ok':1},
    {'underlying_calls_stopped':True},{'committed_artifacts_rolled_back':True},
    {'cancellation_requested':1},{'run_status':'done'},{'request_status':'acknowledged'}])
def test_receipt_codec_does_not_overclaim_or_accept_another_target(patch):
    module=json.dumps(str(ROOT/'web/chat-commands.js'))
    node('const assert=require("assert/strict"),api=require('+module+');'+'''
    const ref={schema_version:1,run_id:'b'.repeat(32),conversation_id:'chat-a'};
    const good={ok:true,run_id:ref.run_id,conversation_id:ref.conversation_id,
      run_status:'running',request_status:'requested',cancellation_requested:true,
      underlying_calls_stopped:null,committed_artifacts_rolled_back:false};
    assert.equal(api.cancellationOutcome({...good,...JSON.parse(process.argv[1])},ref),null);
    ''',patch)


def test_real_local_http_original_dispatch_actual_sessions_and_cooperative_worker(runtime,tmp_path,monkeypatch):
    # Exercise the generation boundary instead of stopping at automatic intake.
    monkeypatch.setenv('TRAVEL_INTAKE_AUTO', 'false')
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from auth.account_manager import AccountManager
    from agent.run_context import current_run
    from agent.trace import JobCancelled
    from server import app
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import server.run_cancellation as cancellation_api
    import llm.user_keys
    monkeypatch.setattr(cancellation_api,'state_path',lambda:runtime.agent._dialogue_store.path)
    monkeypatch.setattr(llm.user_keys,'has_key',lambda *a:pytest.fail('control API requested model credentials'))
    monkeypatch.setenv('REGISTRATION_OPEN','true');monkeypatch.delenv('INVITE_CODE',raising=False)
    manager=AccountManager();tokens={}
    for name,uid in [('synthetic_cancel_a','synthetic-a'),('synthetic_cancel_b','synthetic-b')]:
        account=manager.register(name,'synthetic-pass-123');assert account['success']
        assert manager.link_user_profile(account['account_id'],uid)
        login=manager.login(name,'synthetic-pass-123');assert login['success'];tokens[uid]=login['session_id']
    registry=RouterRegistry();register_chat_routes(registry)
    monkeypatch.setattr(app,'get_registry',lambda:registry)
    for key,value in {'AUTH_ENABLED':'true','PUBLIC_GATEWAY':'true','PUBLIC_CHAT_TRANSPORT':'polling','RATE_LIMIT_ENABLED':'false'}.items():monkeypatch.setenv(key,value)
    class Handler(app.create_handler()):
        _auth_account_mgr=manager
        @property
        def agent(self):raise AssertionError('control API initialized agent')
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    def local_connect(sock,address):
        assert address==('127.0.0.1',server.server_port),'transport escaped isolated test port'
        return _SOCKET_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,'connect',local_connect)
    monkeypatch.setattr(socket,'create_connection',_CREATE_CONNECTION)
    http=Thread(target=server.serve_forever,daemon=True);http.start()
    entered,release=Event(),Event();seen={};failures=[];original=runtime.model.chat
    def controlled_model(*args,**kwargs):
        context=current_run();seen.update(run_id=context.run_id,conversation_id=context.conversation_id)
        entered.set();assert release.wait(8),'test worker was not released'
        return original(*args,**kwargs)
    monkeypatch.setattr(runtime.model,'chat',controlled_model)
    def worker():
        try:runtime.agent.chat_enhanced('synthetic-a','杭州一日游',command_id=KEY)
        except BaseException as error:failures.append(error)
    execution=Thread(target=worker,daemon=True);execution.start()
    def request(path,token=None,body=None):
        conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            headers={'Content-Type':'application/json'}
            if token:headers['Authorization']='Bearer '+token
            conn.request('POST' if body is not None else 'GET',path,
                         body=json.dumps(body) if body is not None else None,headers=headers)
            response=conn.getresponse();return response.status,json.loads(response.read()),dict(response.getheaders())
        finally:conn.close()
    try:
        assert entered.wait(5),'worker never reached controlled model'
        path='/api/chat/commands/'+KEY;cancel='/api/agent/run/cancel'
        for url,body in [(path,None),(cancel,seen)]:
            assert request(url,body=body)[0]==401 and request(url,'invalid-synthetic',body)[0]==401
            assert request(url,tokens['synthetic-b'],body)[0]==404
        status,value,headers=request(path,tokens['synthetic-a'])
        assert status==200 and value['status']=='pending'
        assert value['cancel_ref']=={'schema_version':1,**seen} and value['cancellation_requested'] is False
        assert 'no-store' in headers['Cache-Control']
        assert request(cancel,tokens['synthetic-a'],{**seen,'user_id':'synthetic-b'})[0]==400
        assert request(cancel,tokens['synthetic-a'],{**seen,'run_id':True})[0]==400
        status,first,headers=request(cancel,tokens['synthetic-a'],seen)
        assert status==200 and first['request_status']=='requested' and first['run_status']=='running'
        assert first['underlying_calls_stopped'] is None and first['committed_artifacts_rolled_back'] is False
        assert 'no-store' in headers['Cache-Control'] and request(cancel,tokens['synthetic-a'],seen)[1]==first
        value=request(path,tokens['synthetic-a'])[1]
        assert value['cancellation_requested'] is True and value['status']=='pending'
        assert execution.is_alive() and not failures  # Intent is not an SDK stop acknowledgement.
        assert not runtime.provider.requests
        release.set();execution.join(5)
        assert not execution.is_alive() and len(failures)==1 and isinstance(failures[0],JobCancelled),failures
        status,ack,_=request(cancel,tokens['synthetic-a'],seen)
        assert status==200 and ack['request_status']=='acknowledged' and ack['run_status']=='cancelled'
        final=request(path,tokens['synthetic-a'])[1]
        assert final['status']=='cancelled' and 'cancel_ref' not in final
        journal=RunJournal(runtime.agent._dialogue_store)
        assert journal.public_plan('synthetic-a',seen['conversation_id'],seen['run_id']) is None
        assert len(runtime.model.calls)==1 and not runtime.provider.requests
        with closing(sqlite3.connect(runtime.agent._dialogue_store.path)) as conn:
            assert conn.execute('SELECT COUNT(*) FROM agent_run_cancellations').fetchone()[0]==1
    finally:
        release.set();execution.join(5);server.shutdown();server.server_close();http.join(3)
