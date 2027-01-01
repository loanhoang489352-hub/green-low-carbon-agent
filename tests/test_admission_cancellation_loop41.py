"""Synthetic cancellation before canonical command claim, no provider requests."""
import sqlite3
import tempfile
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import socket
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

import agent.commands as commands
from agent.commands import CommandLedger, read_command_status
from agent.routing.demand import DialogueStateStore
from agent.trace import JobCancelled
from server.job_receipts import JobReceiptStore
from server.chat_jobs import ChatJobStore
from server.errors import APIError
from agent.job_cancellation import request_admission_cancel, JobCancellationUnavailable
from tests.test_chat_polling import routes, Handler, call

KEY='a'*32
JOB='b'*32
DIGEST='c'*64
_NATIVE_SOCKET=socket.socket
_NATIVE_CONNECT=socket.socket.connect
_NATIVE_CREATE_CONNECTION=socket.create_connection
SCHEMA='''CREATE TABLE IF NOT EXISTS agent_job_cancellations (
 job_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, command_id TEXT NOT NULL,
 requested_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);'''


@pytest.fixture(scope='module')
def lease_dir(tmp_path_factory):return tmp_path_factory.mktemp('loop41-owner')


@pytest.fixture
def state(tmp_path,monkeypatch,lease_dir):
    monkeypatch.setattr(tempfile,'tempdir',str(lease_dir))
    store=DialogueStateStore(tmp_path/'synthetic.db')
    JobReceiptStore(store).accept('synthetic-a',JOB,{'command_id':KEY,'command_fingerprint':DIGEST})
    with sqlite3.connect(store.path) as conn:conn.executescript(SCHEMA)
    monkeypatch.setattr(commands,'command_read_paths',lambda:(store.path,tmp_path/'absent-stm.db'))
    return store


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    import llm.client
    import socket
    def denied(*args,**kwargs):raise AssertionError('external socket denied')
    monkeypatch.setattr(socket,'socket',denied);monkeypatch.setattr(socket,'create_connection',denied)


def cancel(state,job=JOB,user='synthetic-a'):
    return request_admission_cancel(state.path,user,KEY,job)


def rows(state,table):
    with sqlite3.connect(state.path) as conn:return conn.execute('SELECT * FROM '+table).fetchall()


def settled(store,user,job):
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
        with store._lock:
            if store._jobs[job].completed_at is not None:return store.poll(user,job)
        time.sleep(.005)
    raise AssertionError('synthetic worker did not exit')


def clear_seed(state):
    with sqlite3.connect(state.path) as conn:
        conn.execute('DELETE FROM agent_job_commands');conn.execute('DELETE FROM agent_job_receipts')


def test_accepted_command_exposes_owned_short_cancel_reference(state):
    value=read_command_status('synthetic-a',KEY)
    assert value.get('admission_cancel_ref')=={'schema_version':1,'command_id':KEY,'job_id':JOB}
    assert value['admission_cancellation_requested'] is False


def test_cancel_intent_prevents_first_command_claim(state):
    with sqlite3.connect(state.path) as conn:
        conn.execute('INSERT INTO agent_job_cancellations(job_id,user_id,command_id) VALUES(?,?,?)',(JOB,'synthetic-a',KEY))
    with pytest.raises(JobCancelled):CommandLedger(state).claim('synthetic-a',KEY,DIGEST)


def test_explicit_intent_is_idempotent_and_only_worker_terminal_acknowledges(state):
    first=cancel(state);saved=rows(state,'agent_job_cancellations')
    assert first==cancel(state) and rows(state,'agent_job_cancellations')==saved
    assert first['request_status']=='requested' and first['admission_status']=='accepted'
    assert first['underlying_calls_stopped'] is None and first['committed_artifacts_rolled_back'] is False
    value=read_command_status('synthetic-a',KEY)
    assert value['status']=='pending' and value['admission_cancellation_requested'] is True
    JobReceiptStore(state).finish('synthetic-a',JOB,'cancelled')
    assert cancel(state)['request_status']=='acknowledged'


@pytest.mark.parametrize('phase',['done','failed','cancelled'])
def test_terminal_without_intent_is_not_claimed_as_a_new_cancel(state,phase):
    JobReceiptStore(state).finish('synthetic-a',JOB,phase)
    result=cancel(state)
    assert result['request_status']=='not_pending' and result['cancellation_requested'] is False
    assert rows(state,'agent_job_cancellations')==[]


def test_first_canonical_claim_wins_without_wrong_stage_intent(state):
    record,won=CommandLedger(state).claim('synthetic-a',KEY,DIGEST)
    assert won and record['status']=='claimed'
    result=cancel(state)
    assert result['request_status']=='transitioned' and result['cancellation_requested'] is False
    assert rows(state,'agent_job_cancellations')==[]
    assert 'admission_cancel_ref' not in read_command_status('synthetic-a',KEY)


def test_owned_scope_and_legacy_schema_do_not_create_cold_state(state,tmp_path):
    assert cancel(state,user='synthetic-b') is None
    assert cancel(state,job='d'*32) is None
    missing=tmp_path/'absent.db'
    assert request_admission_cancel(missing,'synthetic-a',KEY,JOB) is None and not missing.exists()
    with sqlite3.connect(state.path) as conn:conn.execute('DROP TABLE agent_job_cancellations')
    assert 'admission_cancel_ref' not in read_command_status('synthetic-a',KEY)
    with pytest.raises(JobCancellationUnavailable):cancel(state)
    with sqlite3.connect(state.path) as conn:
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='agent_job_cancellations'").fetchone() is None


@pytest.mark.parametrize('damage',['ambiguous','hash','owner','intent_owner'])
def test_damaged_binding_never_saves_or_claims_stopped(state,damage):
    with sqlite3.connect(state.path) as conn:
        if damage=='hash':conn.execute("UPDATE agent_job_commands SET request_hash='private-sentinel'")
        if damage=='owner':conn.execute("UPDATE agent_job_receipts SET user_id='synthetic-b'")
        if damage=='intent_owner':conn.execute('INSERT INTO agent_job_cancellations(job_id,user_id,command_id) VALUES(?,?,?)',(JOB,'synthetic-b',KEY))
    if damage=='ambiguous':JobReceiptStore(state).accept('synthetic-a','d'*32,{'command_id':KEY,'command_fingerprint':DIGEST})
    with pytest.raises(JobCancellationUnavailable) as error:cancel(state)
    assert 'private-sentinel' not in str(error.value)


def test_cancelled_identity_cannot_be_reused_with_a_changed_payload(state):
    cancel(state)
    with pytest.raises(commands.CommandConflict):CommandLedger(state).claim('synthetic-a',KEY,'d'*64)
    assert rows(state,'agent_commands')==[]


def test_broken_cancel_guard_fails_closed_before_claim(state):
    cancel(state)
    with sqlite3.connect(state.path) as conn:conn.execute('DELETE FROM agent_job_commands')
    with pytest.raises(commands.CommandUnavailable):CommandLedger(state).claim('synthetic-a',KEY,DIGEST)
    assert rows(state,'agent_commands')==[]


def test_queued_stop_retains_capacity_until_real_worker_exit(state):
    clear_seed(state)
    store=ChatJobStore(max_running=1,max_queued=1,receipt_store=JobReceiptStore(state))
    entered,release=threading.Event(),threading.Event();business=[]
    def first(emit):entered.set();assert release.wait(5);return {}
    try:
        a=store.start('synthetic-b',first);assert entered.wait(2)
        b=store.start('synthetic-a',lambda emit:business.append(1),command={'command_id':KEY,'command_fingerprint':DIGEST})
        assert cancel(state,job=b)['request_status']=='requested'
        assert store.poll('synthetic-a',b)['status']=='running'
        assert read_command_status('synthetic-a',KEY)['status']=='pending'
        with pytest.raises(APIError) as full:store.start('synthetic-c',lambda emit:{})
        assert full.value.code=='RATE_LIMITED'
        release.set();assert settled(store,'synthetic-b',a)['status']=='done'
        assert settled(store,'synthetic-a',b)['status']=='cancelled' and business==[]
        assert cancel(state,job=b)['request_status']=='acknowledged'
    finally:release.set();store.shutdown(wait=True)


def test_guard_storage_failure_does_not_start_business(state,monkeypatch):
    clear_seed(state);receipts=JobReceiptStore(state);calls=[]
    def broken(*args):raise OSError('synthetic-private-storage')
    monkeypatch.setattr(receipts,'cancel_requested',broken)
    store=ChatJobStore(receipt_store=receipts)
    try:
        job=store.start('synthetic-a',lambda emit:calls.append(1),command={'command_id':KEY,'command_fingerprint':DIGEST})
        value=settled(store,'synthetic-a',job)
        assert value['status']=='failed' and value['error']['code']=='DEPENDENCY_DOWN' and calls==[]
        assert 'synthetic-private' not in json.dumps(value)
    finally:store.shutdown(wait=True)


def test_cancel_api_is_authenticated_scoped_and_cold(state,routes,monkeypatch):
    import server.run_cancellation as api
    registry,_,_=routes
    monkeypatch.setattr(api,'state_path',lambda:state.path)
    route=registry.find('POST','/api/agent/admission/cancel');assert route.auth_required
    with pytest.raises(APIError) as missing:call(registry,Handler(user='synthetic-b'),'POST','/api/agent/admission/cancel',{'command_id':KEY,'job_id':JOB})
    assert missing.value.code=='NOT_FOUND'
    with pytest.raises(APIError) as guest:call(registry,Handler(user=None),'POST','/api/agent/admission/cancel',{'command_id':KEY,'job_id':JOB})
    assert guest.value.code=='UNAUTHORIZED'
    for bad in ({'command_id':KEY,'job_id':JOB,'user_id':'synthetic-a'},{'command_id':KEY,'job_id':'../bad'}):
        with pytest.raises(APIError) as error:call(registry,Handler(user='synthetic-a'),'POST','/api/agent/admission/cancel',bad)
        assert error.value.code=='BAD_REQUEST'
    class ColdHandler(Handler):
        @property
        def agent(self):raise AssertionError('control endpoint initialized agent')
        @agent.setter
        def agent(self,value):pass
    status,result=call(registry,ColdHandler(user='synthetic-a'),'POST','/api/agent/admission/cancel',{'command_id':KEY,'job_id':JOB})
    assert status==200 and result['request_status']=='requested'


def test_location_already_waiting_can_return_but_cancel_blocks_actual_decorated_claim(state,routes,monkeypatch):
    import utils.geolocate
    import server.chat_jobs as jobs
    clear_seed(state);registry,_,_=routes
    entered,release=threading.Event(),threading.Event();business=[]
    def location(**kwargs):entered.set();assert release.wait(5);return SimpleNamespace(to_dict=lambda:{'source':'synthetic'})
    monkeypatch.setattr(utils.geolocate,'best_location',location)
    class Agent:
        _dialogue_store=state
        @commands.idempotent_agent_command
        def chat_enhanced(self,user_id,message,conversation_id=None,trace=None,user_location=None,start_new=False,
                          on_delta=None,cancel_event=None,command_id=None,command_fingerprint=None):
            business.append(1);raise AssertionError('cancelled business entered')
    store=ChatJobStore(receipt_store=JobReceiptStore(state));monkeypatch.setattr(jobs,'get_chat_job_store',lambda:store)
    try:
        status,body=call(registry,Handler(user='synthetic-a',agent=Agent()),'POST','/api/chat/jobs',{'message':'synthetic','command_id':KEY,'start_new':True})
        assert status==202 and entered.wait(2)
        assert cancel(state,job=body['job_id'])['request_status']=='requested'
        release.set();assert settled(store,'synthetic-a',body['job_id'])['status']=='cancelled'
        assert business==[] and rows(state,'agent_commands')==[]
    finally:release.set();store.shutdown(wait=True)


def test_get_reference_never_writes_intent(state,monkeypatch):
    original=sqlite3.connect;actions=[]
    denied={sqlite3.SQLITE_CREATE_TABLE,sqlite3.SQLITE_INSERT,sqlite3.SQLITE_UPDATE,sqlite3.SQLITE_DELETE,sqlite3.SQLITE_ALTER_TABLE}
    def connect(*args,**kwargs):
        conn=original(*args,**kwargs);conn.set_authorizer(lambda action,*rest:sqlite3.SQLITE_DENY if action in denied else sqlite3.SQLITE_OK)
        conn.set_trace_callback(actions.append);return conn
    with monkeypatch.context() as patch:
        patch.setattr(commands.sqlite3,'connect',connect)
        assert read_command_status('synthetic-a',KEY)['admission_cancellation_requested'] is False
    assert rows(state,'agent_job_cancellations')==[] and not any(a.lstrip().startswith('INSERT') for a in actions)


@pytest.mark.parametrize('winner',['cancel','claim'])
def test_two_process_write_transaction_race(state,tmp_path,lease_dir,winner):
    root=Path(__file__).resolve().parents[1];ready=tmp_path/'race-ready'
    code='''import sqlite3,sys
from pathlib import Path
from agent.commands import CommandLedger
from agent.routing.demand import DialogueStateStore
from agent.job_cancellation import request_admission_cancel
original=sqlite3.connect
class Gate(sqlite3.Connection):
 def execute(self,sql,*a,**k):
  result=super().execute(sql,*a,**k)
  wanted='INSERT INTO agent_job_cancellations' if sys.argv[3]=='cancel' else 'INSERT INTO agent_commands('
  if sql.startswith(wanted):Path(sys.argv[2]).write_text('locked');sys.stdin.readline()
  return result
def connect(*a,**k):k['factory']=Gate;return original(*a,**k)
sqlite3.connect=connect
if sys.argv[3]=='cancel':assert request_admission_cancel(sys.argv[1],'synthetic-a','a'*32,'b'*32)['request_status']=='requested'
else:assert CommandLedger(DialogueStateStore(sys.argv[1])).claim('synthetic-a','a'*32,'c'*64)[1]
print('committed',flush=True)
'''
    env=dict(os.environ,PYTHONPATH=str(root/'src'),TMP=str(lease_dir),TEMP=str(lease_dir))
    child=subprocess.Popen([sys.executable,'-c',code,str(state.path),str(ready),winner],env=env,
                           stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        deadline=time.monotonic()+15
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.01)
        assert ready.exists(),child.communicate(timeout=2)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(CommandLedger(state).claim,'synthetic-a',KEY,DIGEST) if winner=='cancel' else pool.submit(cancel,state)
            assert not future.done()
            child.stdin.write('\n');child.stdin.flush()
            if winner=='cancel':
                with pytest.raises(JobCancelled):future.result(timeout=8)
                assert rows(state,'agent_commands')==[]
            else:
                assert future.result(timeout=8)['request_status']=='transitioned'
                assert rows(state,'agent_job_cancellations')==[]
        out,err=child.communicate(timeout=8);assert child.returncode==0 and out.strip()=='committed',err
    finally:
        if child.poll() is None:child.terminate();child.communicate(timeout=5)


def test_exited_admission_is_not_relabelled_cancelled(tmp_path,lease_dir,monkeypatch):
    monkeypatch.setattr(tempfile,'tempdir',str(lease_dir))
    root=Path(__file__).resolve().parents[1];path=tmp_path/'exited.db'
    code='''import sys
from agent.routing.demand import DialogueStateStore
from server.job_receipts import JobReceiptStore
JobReceiptStore(DialogueStateStore(sys.argv[1])).accept('synthetic-a','b'*32,{'command_id':'a'*32,'command_fingerprint':'c'*64})
'''
    result=subprocess.run([sys.executable,'-c',code,str(path)],
        env=dict(os.environ,PYTHONPATH=str(root/'src'),TMP=str(lease_dir),TEMP=str(lease_dir)),capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
    from agent.run_ownership import owner_state
    with sqlite3.connect(path) as conn:
        epoch=conn.execute('SELECT owner_epoch FROM agent_job_receipts').fetchone()[0]
        with owner_state(conn,epoch) as proof:assert proof=='exited'
    response=request_admission_cancel(path,'synthetic-a',KEY,JOB)
    assert response['request_status']=='not_pending' and response['admission_status']=='interrupted'
    assert response['cancellation_requested'] is False
    with sqlite3.connect(path) as conn:
        assert conn.execute('SELECT COUNT(*) FROM agent_job_cancellations').fetchone()[0]==0
        assert conn.execute('SELECT status FROM agent_job_receipts').fetchone()[0]=='accepted'


def test_real_authenticated_http_control_does_not_initialize_agent(state,tmp_path,monkeypatch):
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from server import app
    from server.router import RouterRegistry
    from server.routers.chat import register_chat_routes
    import server.run_cancellation as cancellation_api
    import auth.account_manager as accounts
    monkeypatch.setattr(accounts,'DB_PATH',str(tmp_path/'synthetic-accounts.db'))
    monkeypatch.setattr(accounts.AccountManager,'_initialized',False)
    monkeypatch.setenv('REGISTRATION_OPEN','true');monkeypatch.delenv('INVITE_CODE',raising=False)
    manager=accounts.AccountManager();tokens={}
    for name,user in [('admission_a','synthetic-a'),('admission_b','synthetic-b')]:
        account=manager.register(name,'synthetic-password');assert account['success']
        assert manager.link_user_profile(account['account_id'],user)
        tokens[user]=manager.login(name,'synthetic-password')['session_id']
    registry=RouterRegistry();register_chat_routes(registry)
    monkeypatch.setattr(app,'get_registry',lambda:registry)
    monkeypatch.setattr(cancellation_api,'state_path',lambda:state.path)
    for key,value in {'AUTH_ENABLED':'true','PUBLIC_GATEWAY':'true','RATE_LIMIT_ENABLED':'false'}.items():monkeypatch.setenv(key,value)
    class HTTPHandler(app.create_handler()):
        _auth_account_mgr=manager
        @property
        def agent(self):raise AssertionError('control API initialized agent')
        def log_message(self,*args):pass
    monkeypatch.setattr(socket,'socket',_NATIVE_SOCKET)
    server=ThreadingHTTPServer(('127.0.0.1',0),HTTPHandler)
    def connect(sock,address):
        assert address==('127.0.0.1',server.server_port),'escaped local synthetic HTTP'
        return _NATIVE_CONNECT(sock,address)
    monkeypatch.setattr(socket.socket,'connect',connect)
    monkeypatch.setattr(socket,'create_connection',_NATIVE_CREATE_CONNECTION)
    worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
    def request(token=None,data=None):
        connection=HTTPConnection('127.0.0.1',server.server_port,timeout=3)
        try:
            headers={'Content-Type':'application/json'}
            if token:headers['Authorization']='Bearer '+token
            connection.request('POST','/api/agent/admission/cancel',json.dumps(data or {'command_id':KEY,'job_id':JOB}),headers)
            response=connection.getresponse();return response.status,json.loads(response.read()),dict(response.getheaders())
        finally:connection.close()
    try:
        assert request()[0]==401 and request('invalid-synthetic')[0]==401
        assert request(tokens['synthetic-b'])[0]==404
        assert request(tokens['synthetic-a'],{'command_id':KEY,'job_id':JOB,'user_id':'synthetic-b'})[0]==400
        status,value,headers=request(tokens['synthetic-a'])
        assert status==200 and value['request_status']=='requested' and value['underlying_calls_stopped'] is None
        assert 'no-store' in headers['Cache-Control'] and request(tokens['synthetic-a'])[1]==value
        assert len(rows(state,'agent_job_cancellations'))==1
    finally:server.shutdown();server.server_close();worker.join(3)


@pytest.mark.parametrize('scenario',['requested','acknowledged','transitioned','not_pending','already_requested','canonical_handoff',
                                    'changed','malformed','foreign_command','double_click','lost_post','bad_receipt','identity_change','old_helper','validators'])
def test_native_admission_recovery_contract(scenario):
    root=Path(__file__).resolve().parents[1]
    result=subprocess.run(['node',str(root/'tests/admission_cancellation_loop41.cjs'),scenario,str(root)],
                          capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stdout+result.stderr


def test_published_startup_regression_stays_fixed_in_cumulative_html():
    root=Path(__file__).resolve().parents[1]
    for name,count in [('connection_startup_ui_20261104.cjs',8),('connection_status_ui_20261104.cjs',19)]:
        result=subprocess.run(['node',str(root/'tests'/name),str(root/'web/index.html')],capture_output=True,text=True,timeout=15)
        assert result.returncode==0,result.stdout+result.stderr
        value=json.loads(result.stdout)
        assert value['total']==value['passed']==count and value['failed']==0


def test_cancelled_same_payload_json_request_returns_structured_conflict(state,routes):
    registry,_,_=routes
    body={'message':'synthetic','command_id':KEY,'start_new':True}
    digest=commands.fingerprint({'message':'synthetic','conversation_id':None,'plan_action':None,'location':None,'start_new':True})
    with sqlite3.connect(state.path) as conn:conn.execute('UPDATE agent_job_commands SET request_hash=?',(digest,))
    cancel(state);business=[]
    class Agent:
        _dialogue_store=state
        @commands.idempotent_agent_command
        def chat_enhanced(self,user_id,message,conversation_id=None,user_location=None,start_new=False,
                          command_id=None,command_fingerprint=None):
            business.append(1);raise AssertionError('cancelled business entered')
    with pytest.raises(APIError) as error:
        call(registry,Handler(user='synthetic-a',agent=Agent()),'POST','/api/chat/enhanced',body)
    assert error.value.status==409 and error.value.code=='CONFLICT'
    assert error.value.extra.get('reason_code')=='COMMAND_CANCELLED'
    assert business==[] and rows(state,'agent_commands')==[]


def test_late_unclaimed_worker_result_is_not_published_after_durable_stop(state):
    clear_seed(state);entered,release=threading.Event(),threading.Event()
    store=ChatJobStore(receipt_store=JobReceiptStore(state))
    def work(emit):entered.set();assert release.wait(5);return {'message':'synthetic-late-result'}
    try:
        job=store.start('synthetic-a',work,command={'command_id':KEY,'command_fingerprint':DIGEST})
        assert entered.wait(2) and cancel(state,job=job)['request_status']=='requested'
        release.set();value=settled(store,'synthetic-a',job)
        assert value['status']=='cancelled' and value['result'] is None
        assert cancel(state,job=job)['request_status']=='acknowledged'
    finally:release.set();store.shutdown(wait=True)
